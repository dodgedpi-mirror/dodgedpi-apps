import unittest

from mirror import parse_badging, check_parts, merge_index, unreferenced_tags

DISCORD = "3c39d23cf9367849a5c699395647fe0e5bfea5a1f1f40d8c717ddc70f8bfa113"
ROBLOX1 = "2bebd189e8d3106401347056c93d045b61e20e22d0c3cbed85474aeb00a3d12a"
ROBLOX2 = "44932ea35a17a267372d71b54d1a0cb3da0dca5113e94406ae2fe18090ba1477"
ALLOWED = {"com.discord": {DISCORD}, "com.roblox.client": {ROBLOX1, ROBLOX2}}


def info(code=356011, name="", certs=(DISCORD,), package="com.discord"):
    return dict(package=package, version_code=code, version_name=name, certs=set(certs))


def build(code):
    return {"versionCode": code, "versionName": "v", "parts": []}


def entry(pkg, abi, code):
    return {"package": pkg, "name": pkg, "abis": {abi: build(code)}}


class CheckParts(unittest.TestCase):
    def test_accepts_official(self):
        infos = [info(name="356.11 - Stable"), info()]
        self.assertEqual(check_parts("com.discord", infos, ALLOWED), (356011, "356.11 - Stable"))

    def test_accepts_second_roblox_signer(self):
        infos = [info(24086, "2.1", {ROBLOX2}, "com.roblox.client")]
        self.assertEqual(check_parts("com.roblox.client", infos, ALLOWED), (24086, "2.1"))

    def test_rejects_foreign_cert(self):
        with self.assertRaises(ValueError):
            check_parts("com.discord", [info(name="x"), info(certs={"ab" * 32})], ALLOWED)

    def test_rejects_no_cert(self):
        with self.assertRaises(ValueError):
            check_parts("com.discord", [info(name="x", certs=())], ALLOWED)

    def test_rejects_mixed_version_codes(self):
        with self.assertRaises(ValueError):
            check_parts("com.discord", [info(name="x"), info(code=1)], ALLOWED)

    def test_rejects_wrong_package(self):
        with self.assertRaises(ValueError):
            check_parts("com.discord", [info(name="x", package="com.evil")], ALLOWED)


class MergeIndex(unittest.TestCase):
    def test_failed_fetch_keeps_old_entry(self):
        old = {"apps": [entry("com.discord", "arm64-v8a", 356000)]}
        old["apps"][0]["abis"]["armeabi-v7a"] = build(356000)
        new, changed = merge_index(old, {("com.discord", "arm64-v8a"): build(356011),
                                         ("com.discord", "armeabi-v7a"): None})
        abis = new["apps"][0]["abis"]
        self.assertTrue(changed)
        self.assertEqual(abis["arm64-v8a"]["versionCode"], 356011)
        self.assertEqual(abis["armeabi-v7a"]["versionCode"], 356000)

    def test_same_version_is_not_a_change(self):
        old = {"apps": [entry("com.discord", "arm64-v8a", 356011)]}
        _, changed = merge_index(old, {("com.discord", "arm64-v8a"): build(356011)})
        self.assertFalse(changed)

    def test_new_app_is_added(self):
        new, changed = merge_index({"apps": []}, {("com.discord", "arm64-v8a"): build(1)})
        self.assertTrue(changed)
        self.assertEqual(new["apps"][0]["package"], "com.discord")
        self.assertEqual(new["apps"][0]["name"], "Discord")


class Tags(unittest.TestCase):
    def test_unreferenced_tags(self):
        self.assertEqual(
            unreferenced_tags({"discord-arm64-v8a-356011"},
                              ["discord-arm64-v8a-356000", "discord-arm64-v8a-356011", "v1"]),
            ["discord-arm64-v8a-356000"])


class Badging(unittest.TestCase):
    def test_parses(self):
        self.assertEqual(parse_badging("package: name='a.b' versionCode='5' versionName='1.2' x='y'"), ("a.b", 5, "1.2"))
        self.assertEqual(parse_badging("package: name='a.b' versionCode='5'"), ("a.b", 5, ""))

    def test_no_match_is_value_error(self):
        with self.assertRaises(ValueError):
            parse_badging("garbage")


if __name__ == "__main__":
    unittest.main()
