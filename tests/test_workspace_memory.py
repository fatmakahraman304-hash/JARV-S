"""Workspace and native FRIDAY read and write the same durable memory."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core.workspace_memory import WorkspaceStore,remember,context
from memory import memory_manager as memory
from integrations.workspace.engine.store import Store


class SharedMemory(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name,value in [('MEMORY_PATH','long_term.json'),('BACKUP_PATH','long_term.json.bak'),('ARCHIVE_PATH','archive.json'),('_LEGACY_MEMORY_PATH','absent.json')]:
            self.enterContext(patch.object(memory,name,self.root/value))

    def test_workspace_note_is_visible_to_existing_friday_memory(self):
        remember('Kısa Türkçe yanıtları seviyorum')
        remember('Kısa Türkçe yanıtları seviyorum')
        notes=memory.load_memory()['notes']
        self.assertEqual(len(notes),1)
        self.assertIn('Türkçe',context(''))

    def test_native_note_is_recalled_by_workspace_agent(self):
        memory.remember('şehir','Antalya','identity')
        self.assertIn('Antalya',context(''))

    def test_preferences_preserve_legacy_fallback_and_allow_clear(self):
        store=WorkspaceStore(self.root/'workspace')
        Store.set_setting(store,'memory','Önceki tercihler')
        self.assertEqual(store.setting('memory'),'Önceki tercihler')
        store.set_setting('memory','Yeni tercihler')
        self.assertEqual(memory.load_memory()['preferences']['workspace_preferences']['value'],'Yeni tercihler')
        store.set_setting('memory','')
        self.assertEqual(store.setting('memory'),'')
