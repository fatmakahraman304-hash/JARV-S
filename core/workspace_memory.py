"""Workspace preferences and agent recall use FRIDAY's existing durable memory."""
import hashlib
from integrations.workspace.engine.store import Store


class WorkspaceStore(Store):
    def setting(self,key,default=None):
        if key=='memory':
            from memory.memory_manager import load_memory
            prefs=load_memory().get('preferences',{})
            if 'workspace_preferences' in prefs:
                value=prefs['workspace_preferences']
                return str(value.get('value','')) if isinstance(value,dict) else str(value)
            return super().setting(key,'') or ''
        return super().setting(key,default)

    def set_setting(self,key,value):
        if key=='memory':
            from memory.memory_manager import remember
            remember('workspace_preferences',str(value),'preferences')
            return
        return super().set_setting(key,value)


def context(query='',legacy=''):
    from memory.memory_manager import load_memory,format_memory_for_prompt,search_memory
    text=search_memory(query,limit=12) if query else format_memory_for_prompt(load_memory())
    return '\n'.join(part for part in (text,legacy) if part)


def remember(text):
    from memory.memory_manager import remember as save
    value=str(text).strip()
    if not value:raise ValueError('Hatırlanacak not boş olamaz')
    if len(value)>30000:raise ValueError('Not çok uzun')
    return save('workspace_'+hashlib.sha256(value.encode()).hexdigest()[:16],value,'notes')
