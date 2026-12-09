import hashlib
import io
import tarfile
import unittest
from unittest.mock import patch
import json
import tempfile
from pathlib import Path
from folio_backup import Stack, inspect_files, verify_archive, hash_file

def archive(name,body):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w') as t:
        member=tarfile.TarInfo(name);member.size=len(body);t.addfile(member,io.BytesIO(body))
    stream.seek(0);return stream

class BackupTests(unittest.TestCase):
    def test_personal_backup_and_restore_use_personal_image_and_port(self):
        for stack in (Stack('folio-personal',18765),Stack('folio-restore-check',19766,personal=True)):
            with patch('folio_backup.subprocess.run') as run:
                stack.run(['ps'])
                args=run.call_args.args[0]
                self.assertIn('compose.personal.yaml',args)
                self.assertEqual(stack.env['FOLIO_PERSONAL_PORT'],stack.env['FOLIO_PORT'])

    def test_offline_verification_counts_unique_originals_and_detects_missing_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            digest=hashlib.sha256(b'original').hexdigest()
            (root/'files.tar').write_bytes(archive('originals/'+digest[:2]+'/'+digest,b'original').getvalue())
            (root/'database.dump').write_bytes(b'fixture')
            manifest={'format':1,'versions':[digest],'documents':1,
                'hashes':{n:hash_file(root/n) for n in ('files.tar','database.dump')}}
            (root/'manifest.json').write_text(json.dumps(manifest))
            before=[(p.name,p.stat().st_mtime_ns) for p in sorted(root.iterdir())]
            self.assertEqual(verify_archive(root)['documents'],1)
            self.assertEqual(before,[(p.name,p.stat().st_mtime_ns) for p in sorted(root.iterdir())])
            manifest['versions']=['0'*64]
            (root/'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):verify_archive(root)

    def test_checksum_and_archive_path(self):
        digest=hashlib.sha256(b'original').hexdigest()
        name='originals/'+digest[:2]+'/'+digest
        self.assertEqual(inspect_files(archive(name,b'original')),{digest})
        for bad,data in [(name,b'corrupt'),('../'+digest,b'original')]:
            with self.assertRaises(ValueError):inspect_files(archive(bad,data))

