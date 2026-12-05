"""In-process local FRIDAY workspace with FRIDAY's scheduler and shared models."""
from __future__ import annotations
import threading
import time
from pathlib import Path
from integrations.workspace import server as application
from integrations.workspace.engine.runtime import Runtime,Cancelled
from core.workspace_memory import WorkspaceStore as Store


class FridayRuntime(Runtime):
    def __init__(self,store,engine,player=None):
        super().__init__(store);self.player=player;self.engine=engine;self.engine_flags={}
        from core.tasks.workspaces import register
        register(engine,'workspace',self.execute)
        register(engine,'umay',self.execute)

    def work(self):
        from core.tasks.workspaces import enqueue
        from core.workspace_resources import group
        while not self.stopping.is_set():
            error = None
            try:
                for row in self.store.rows("SELECT id,kind FROM jobs WHERE status='queued' ORDER BY created"):
                    if self.stopping.is_set(): break
                    try:
                        task=enqueue(self.engine,'workspace',row['id'],'FRIDAY · '+row['kind'],resource_group=group(row['kind']))
                        if task['status'] in ('cancelled','failed','needs_review'):
                            self.store.update_job(row['id'],'cancelled' if task['status']=='cancelled' else 'interrupted',error=task.get('error') or 'FRIDAY görevi durduruldu')
                    except Exception as exc:
                        error = exc
            except Exception as exc:
                error = exc
            failures = self.heartbeat('queue', error)
            if failures == 1 or (failures and failures % 10 == 0):
                import logging
                logging.getLogger(__name__).warning('FRIDAY queue delayed: %s', type(error).__name__)
            self.stopping.wait(min(5, .5 * 2 ** min(failures, 4)))

    def check(self,identifier):
        super().check(identifier)
        flags=self.engine_flags.get(identifier,{})
        if flags.get('cancel') or flags.get('halt') or flags.get('finish'): raise Cancelled('FRIDAY görevi durdurdu')

    def execute(self,identifier,flags):
        from integrations.workspace.engine.jobs import execute_job
        if self.stopping.is_set(): return 'needs_review','FRIDAY kapatılıyor'
        with self.lock:
            with self.store.connect() as db:
                claimed=db.execute("UPDATE jobs SET status='running',updated=? WHERE id=? AND status='queued'",(time.time(),identifier)).rowcount
            if not claimed:
                job=self.store.job(identifier)
                return {'completed':'done','cancelled':'cancelled'}.get(job['status'],'needs_review'),'FRIDAY kaydı · '+job['status']
            self.cancel_events[identifier]=threading.Event();self.engine_flags[identifier]=flags

        try:
            self.check(identifier);result=execute_job(self,self.store.job(identifier));self.check(identifier)
            self.store.update_job(identifier,'completed',result);self.record_event(identifier,'Görev tamamlandı')
            self.publish_result(identifier)
            return 'done',str(result.get('answer') or 'FRIDAY çıktıları hazır')[:4000] if isinstance(result,dict) else 'FRIDAY çıktıları hazır'
        except Cancelled:
            interrupted=flags.get('halt') or self.stopping.is_set()
            self.store.update_job(identifier,'interrupted' if interrupted else 'cancelled');self.record_event(identifier,'Görev durduruldu')
            return 'needs_review' if interrupted else 'cancelled','Görev durduruldu'
        except Exception as exc:
            self.store.update_job(identifier,'failed',error=str(exc));self.record_event(identifier,'Hata · '+str(exc))
            return 'failed',str(exc)[:1000]
        finally:
            with self.lock:
                self.cancel_events.pop(identifier,None);self.engine_flags.pop(identifier,None)
                self.phases.pop(identifier,None)

    def record_event(self,identifier,message):
        """An optional activity entry must not replace a durable job outcome."""
        try:self.store.event(identifier,message)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('FRIDAY activity entry could not be saved for %s',identifier)


    def publish_result(self,identifier):
        """Delivery failure must never reclassify or repeat a completed operation."""
        message='FRIDAY görevi tamamlandı · '+identifier
        try:
            logger=getattr(self.player,'write_log',None)
            if callable(logger):logger(message)
        except Exception:pass
        try:
            from core import sync_hub
            if sync_hub.settings().get('gist_id'):
                sync_hub.deliver_to_voice('FRIDAY görevi tamamlandı',message+' Sonuç Komuta Merkezi içinde hazır.')
        except Exception:
            try:self.store.event(identifier,'Cihaz bildirimi iletilemedi. Görev sonucu kaydedildi.')
            except Exception:pass


class FridayHandler(application.Handler):
    def do_GET(self):
        from urllib.parse import urlparse
        if urlparse(self.path).path=='/command-center.js' and self.valid_host():
            body=(Path(__file__).resolve().parent.parent/'web'/'workspace.js').read_bytes()
            self.send_response(200);self.send_header('Content-Type','application/javascript');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-cache');self.end_headers();self.wfile.write(body);return
        return super().do_GET()

    def get_api(self,route,query):
        if route=='/api/friday':
            from core.workspace_models import snapshot
            return self.reply(200,snapshot())
        return super().get_api(route,query)

    def post_api(self,route,data):
        if route=='/api/command':
            from core.workspace_commands import dispatch
            return self.reply(200,dispatch(data,controller=self.server.controller))
        if route=='/api/friday-routing':
            from memory.config_manager import save_workspace_routing
            save_workspace_routing(data.get('routing'));return self.reply(200,{'ok':True})
        if route=='/api/friday-test':
            import time
            from core import gemini
            result=gemini.agent_message([{'role':'user','content':'Yalnızca Hazır yaz.'}],provider=data.get('provider',''))
            return self.reply(200,{'ok':bool(result.get('content')),'at':time.time()})
        if route=='/api/friday-settings':
            self.server.settings_requested.set();return self.reply(200,{'ok':True})
        if route=='/api/provider': raise ValueError('Sağlayıcıları FRIDAY Motor ve Sağlayıcılar ekranından düzenle')
        if route=='/api/config': data={k:v for k,v in data.items() if k not in ('model','provider','key','clear_key','providers','routing')}
        return super().post_api(route,data)


class Controller:
    def __init__(self,player=None,ready=None,root=None,engine=None):
        self.player=player;self.root=Path(root) if root else Path(__file__).resolve().parent.parent/'memory'/'workspace'
        legacy=Path(__file__).resolve().parent.parent/'memory'/'umay'
        if root is None and legacy.exists() and not self.root.exists():self.root=legacy
        self.engine=engine;self.server=None;self.thread=None;self._lock=threading.Lock()
        self.settings_requested=threading.Event();self.error=''

    def start(self):
        with self._lock:
            if self.server: return self.url
            from core.tasks.desktop import ensure
            engine=self.engine or ensure(self.player);store=Store(self.root,recover=False)
            store.set_setting('model',{'endpoint':'http://friday.internal','model':'general','provider':'friday'})
            port=int(store.setting('friday_port',0))
            try:
                server=application.Server(('127.0.0.1',port),store,runtime_factory=lambda s:FridayRuntime(s,engine,self.player),handler=FridayHandler)
            except OSError:
                server=application.Server(('127.0.0.1',0),store,runtime_factory=lambda s:FridayRuntime(s,engine,self.player),handler=FridayHandler)
            store.set_setting('friday_port',server.server_port)
            server.settings_requested=self.settings_requested;server.controller=self;self.server=server
            self.thread=threading.Thread(target=server.serve_forever,daemon=True,name='friday-workspace-http');self.thread.start()
            return self.url

    @property
    def url(self): return f'http://127.0.0.1:{self.server.server_port}/' if self.server else ''

    def snapshot(self): return {'url':self.url,'error':self.error,'running':bool(self.server)}

    def stop(self):
        with self._lock:
            server=self.server
            if server:
                server.runtime.stop();server.shutdown();server.server_close()
                if self.thread and self.thread is not threading.current_thread(): self.thread.join(3)
                # Stop the queue scanner and clock before their storage is released.
                deadline=time.monotonic()+3
                for thread in (server.runtime.worker,server.runtime.clock):
                    if thread.ident is not None and thread is not threading.current_thread():
                        thread.join(max(0,deadline-time.monotonic()))
                self.server=None


_controller=None
_controller_lock=threading.Lock()


def bind(controller):
    global _controller
    with _controller_lock:_controller=controller


def current():
    with _controller_lock:return _controller


def ensure(player=None):
    global _controller
    with _controller_lock:
        if _controller is None:_controller=Controller(player)
        controller=_controller
        if player is not None:
            controller.player=player
            if controller.server:controller.server.runtime.player=player
    controller.start()
    return controller
