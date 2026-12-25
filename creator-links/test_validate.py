import unittest
import tempfile
from pathlib import Path
import json
from validate import FORMAT, normalized, validate, parse

class Tests(unittest.TestCase):
    def doc(self, links=(), blacklist=()):
        return {"format":FORMAT,"version":1,"links":list(links),"blacklist":list(blacklist)}
    def test_blacklist_overrides_manual_even_reversed(self):
        a = ["patreon","1","fanbox","2"]
        b = ["gumroad","3","fanbox","2"]
        positive = self.doc([a,b,a[2:]+a[:2]])
        negative = self.doc(blacklist=[a[2:]+a[:2]])
        self.assertEqual(normalized(positive,negative),
                         self.doc([["fanbox","2","gumroad","3"]],[["fanbox","2","patreon","1"]]))
        with self.assertRaises(ValueError):
            validate(self.doc([a],[a[2:]+a[:2]]))
        with self.assertRaises(ValueError):
            validate(self.doc([b,b]))
    def test_forbid_extra_private_metadata_and_invalid_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"map.json"
            doc=self.doc()
            doc["followed"]=["private"]
            path.write_text(json.dumps(doc))
            with self.assertRaises(ValueError): parse(path)
            with self.assertRaises(ValueError):
                normalized(self.doc([["patreon","https://private.invalid","fanbox","2"]]))
            path.write_text('{"format":"argonaut-creator-links","version":1,"version":1,"links":[],"blacklist":[]}')
            with self.assertRaises(ValueError): parse(path)

if __name__ == "__main__":
    unittest.main()
