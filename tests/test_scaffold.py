import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class Scaffold(unittest.TestCase):
    def test_contract(self):
        self.assertIn("Elevator Protocol", (ROOT/"CONTRACT.md").read_text())
    def test_license(self):
        self.assertIn("MIT", (ROOT/"LICENSE").read_text())
if __name__ == "__main__":
    unittest.main()
