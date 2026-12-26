import html
import re
import unittest
from pathlib import Path

from geoplateforme_usage_stats.core.help_texts import TOPICS

ROOT = Path(__file__).resolve().parents[1] / "geoplateforme_usage_stats"
# where a label can be written: the widgets and the few lists they are built from
SOURCES = [*ROOT.glob("ui/*.py"), ROOT / "core" / "summary_service.py"]
ON_SCREEN_ONLY = {"Ctrl", "Maj"}  # keys of the keyboard


class HelpTextsTests(unittest.TestCase):
    def test_every_label_named_by_the_help_exists_in_the_interface(self):
        interface = "\n".join(path.read_text(encoding="utf-8") for path in SOURCES)
        for key, (_title, body) in TOPICS.items():
            for label in re.findall(r"<b>(.*?)</b>", body, re.S):
                label = html.unescape(" ".join(label.split()))
                if label not in ON_SCREEN_ONLY:
                    with self.subTest(topic=key, label=label):
                        self.assertIn(label, interface)


if __name__ == "__main__":
    unittest.main()
