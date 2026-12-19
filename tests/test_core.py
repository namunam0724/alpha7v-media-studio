"""Unit tests for core database, metadata, and importer modules."""

import tempfile
import unittest
from pathlib import Path
from PIL import Image

from core.database import CatalogDatabase
from core.importer import detect_sony_media_roots, import_files, scan_source_folder


class TestAlpha7VCore(unittest.TestCase):
    def test_scan_and_import_sony_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            card = tmp_path / "sd_card"
            dcim = card / "DCIM" / "100MSDCF"
            clip = card / "PRIVATE" / "M4ROOT" / "CLIP"
            dcim.mkdir(parents=True)
            clip.mkdir(parents=True)

            # Create a dummy JPEG with EXIF DateTimeOriginal
            jpg_path = dcim / "DSC00001.JPG"
            img = Image.new("RGB", (320, 240), color=(40, 120, 200))
            exif = img.getexif()
            exif[36867] = "2026:12:14 09:30:00"
            exif[272] = "ILCE-7M5"
            img.save(jpg_path, exif=exif)

            # Create a dummy MP4 + Sony sidecar XML
            mp4_path = clip / "C0001.MP4"
            mp4_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100)
            xml_path = clip / "C0001M01.XML"
            xml_path.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<NonRealTimeMeta>\n'
                '  <CreationDate value="2026-12-14T10:15:30+09:00"/>\n'
                '  <Device manufacturer="Sony" modelName="ILCE-7M5"/>\n'
                '  <Lens modelName="FE 24-70mm F2.8 GM II"/>\n'
                '</NonRealTimeMeta>\n',
                encoding="utf-8",
            )

            # Also place a video outside PRIVATE/M4ROOT/CLIP next to DCIM
            extra_vid = card / "PRIVATE" / "AVCHD" / "BDMV" / "STREAM"
            extra_vid.mkdir(parents=True)
            (extra_vid / "00001.MTS").write_bytes(b"\x00" * 128)

            roots = detect_sony_media_roots(card)
            self.assertEqual(roots, [card])

            db = CatalogDatabase(tmp_path / "catalog.db")
            thumb_dir = tmp_path / "thumbs"
            scanned = scan_source_folder(card, db)
            self.assertEqual(len(scanned), 3)

            dest = tmp_path / "dest"
            res = import_files(scanned, dest, db, folder_pattern="YYYY/YYYY-MM-DD", thumb_dir=thumb_dir)
            self.assertEqual(res.imported_count, 3)
            self.assertEqual(res.error_count, 0)
            self.assertTrue((dest / "2026" / "2026-12-14" / "DSC00001.JPG").exists())
            self.assertTrue((dest / "2026" / "2026-12-14" / "C0001.MP4").exists())
            self.assertTrue((dest / "2026" / "2026-12-14" / "C0001M01.XML").exists())

            # Re-scanning should detect duplicates
            scanned2 = scan_source_folder(card, db)
            self.assertTrue(all(sf.is_duplicate for sf in scanned2))

            # Verify DB queries & updates
            items = db.query_media(date_prefix="2026-12-14")
            self.assertEqual(len(items), 2)
            db.update_rating(items[0]["id"], 5)
            db.update_flag(items[0]["id"], 1)
            stats = db.get_stats()
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["picks"], 1)


if __name__ == "__main__":
    unittest.main()
