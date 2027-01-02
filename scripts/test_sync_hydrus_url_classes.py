import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from sync_hydrus_url_classes import DEST, STEM, inspect, stage

class TestUrlClasses(unittest.TestCase):
    def setUp(self):
        self.pack=(DEST/(STEM+".zip")).read_bytes()

    def test_native_payloads_agree_and_stage_is_idempotent(self):
        files=inspect(self.pack)
        self.assertGreater(len(files),10)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"classes"
            stage(self.pack,root)
            times={n:(root/n).stat().st_mtime_ns for n in files}
            stage(self.pack,root)
            self.assertEqual(times,{n:(root/n).stat().st_mtime_ns for n in files})
            self.assertEqual((root/(STEM+".json")).read_bytes(),files[STEM+".json"])

    def test_disallow_zip_path_escape_and_wrong_payload(self):
        for name in ("../outside.json", "individual/../../outside.json", "unknown.py"):
            b=io.BytesIO()
            with zipfile.ZipFile(b,"w") as z:
                z.writestr(name,"bad")
            with self.assertRaises(ValueError):
                inspect(b.getvalue())
        b=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.pack)) as src, zipfile.ZipFile(b,"w") as dst:
            for n in src.namelist():
                dst.writestr(n,b"not a png" if n==STEM+".png" else src.read(n))
        with self.assertRaises(ValueError):
            inspect(b.getvalue())

    def test_keep_manual_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"classes"
            stage(self.pack,root)
            p=next((root/"individual").glob("*.json"))
            p.write_text("manual edit")
            with self.assertRaises(ValueError):
                stage(self.pack,root)
            self.assertEqual(p.read_text(),"manual edit")

if __name__=="__main__":
    unittest.main()
