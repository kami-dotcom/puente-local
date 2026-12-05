from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import runtime_paths
import desktop
import json


class PortablePathTests(unittest.TestCase):
    def test_occupied_port_cannot_be_reused_by_a_different_application(self):
        first = desktop.server.make_server(0)
        self.addCleanup(first.server_close)
        with self.assertRaises(OSError):
            desktop.server.make_server(first.server_port)

    def test_new_executable_does_not_reuse_an_old_server(self):
        with patch.object(desktop, 'local_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps({'app_id': 'puente-groq', 'version': '0.1.0'}).encode()
            self.assertFalse(desktop.existing_instance(8765))
            response.read.return_value = json.dumps({'app_id': desktop.server.APP_ID, 'version': desktop.server.VERSION}).encode()
            self.assertTrue(desktop.existing_instance(8765))

    def test_frozen_counters_live_next_to_exe_not_in_temporary_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / 'Puente.exe'
            with patch.dict(os.environ, {}, clear=True), patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'executable', str(executable)):
                self.assertEqual(runtime_paths.data_directory(), Path(folder) / 'Puente-datos')

    def test_source_and_explicit_data_locations(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(runtime_paths.data_directory(), runtime_paths.RESOURCE_ROOT / '.runtime')
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'PUENTE_DATA_DIR': folder}):
            self.assertEqual(runtime_paths.data_directory(), Path(folder))
