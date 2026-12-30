import json
import os
import runpy
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import nightly as n

fingerprint = runpy.run_path(str(Path(__file__).with_name("php-packages.py")))["fingerprint"]


class Nightly(unittest.TestCase):
    def test_patch_triggers_refresh_but_unrelated_packages_do_not(self):
        index = "Package: php8.6-cli\nVersion: 8.6.0\n\nPackage: php8.6-redis\nVersion: 1"
        original = fingerprint(index, ["8.6"])
        self.assertEqual(original, fingerprint(index + "2", ["8.6"]))
        self.assertNotEqual(original, fingerprint(index.replace("8.6.0", "8.6.1"), ["8.6"]))
        with self.assertRaises(ValueError):
            fingerprint(index, ["8.5", "8.6"])

    def test_activation_and_rollback(self):
        old, new = [n.IMAGE + "sha256:" + digit * 64 for digit in "ab"]
        spec = {"containers": [{"name": "runner", "image": old}],
                "volumes": [{"name": "dind-externals", "image": {"reference": old}}]}
        before = {"template": {"spec": spec}, "minRunners": 4, "maxRunners": 8}
        after = json.loads(json.dumps(before))
        n.image(after["template"]["spec"], new)
        history = json.dumps([dict(revision=4, status="deployed", chart=n.CHART[2:-4])])
        with tempfile.TemporaryDirectory() as tmp, patch.object(n, "published", return_value=new), \
                patch.object(n, "helm", return_value=history) as helm, patch.object(n, "check"), \
                patch.object(n, "wait_pool") as wait:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                n.STATE.mkdir()
                n.save(n.VALUES, before)
                n.save(n.READY, dict(before=before, after=after, tested=time.time()))
                wait.side_effect = [None, TimeoutError(), None]
                with self.assertRaises(TimeoutError):
                    n.deploy(before)
                self.assertEqual(helm.call_args.args[:3], ("rollback", n.POOL, "4"))
                self.assertEqual(json.loads(n.VALUES.read_text()), before)
                self.assertFalse(n.PENDING.exists())
                self.assertEqual(json.loads(n.FAILED.read_text()), new)
                n.FAILED.unlink()
                n.save(n.READY, dict(before=before, after=after, tested=time.time()))
                wait.side_effect = None
                n.deploy(before)
                self.assertEqual(n.image(json.loads(n.VALUES.read_text())["template"]["spec"]), new)
                self.assertFalse(n.PENDING.exists())
            finally:
                os.chdir(cwd)
