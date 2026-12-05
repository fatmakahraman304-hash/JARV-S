"""The shared phone UI talks to the real workspace, including lost-response recovery."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX','1')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS','--disable-gpu --disable-dev-shm-usage')
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtCore import QCoreApplication,Qt,QUrl
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWidgets import QApplication
from gui.workspace_panel import QWebEngineView
from core.workspace_service import Controller
from core.tasks.engine import TaskEngine

ROOT=Path(__file__).resolve().parents[1]


class PhoneCommandCenter(unittest.TestCase):
    def wait(self,condition):
        until=time.monotonic()+12
        while time.monotonic()<until:
            self.app.processEvents()
            if condition():return
            time.sleep(.01)
        self.fail('Phone UI did not finish')

    def js(self,view,source):
        values=[];view.page().runJavaScript(source,lambda v:values.append(v));self.wait(lambda:bool(values));return values[0]

    def test_phone_sizes_submit_and_recover_lost_response_without_duplicate(self):
        if QWebEngineView is None:self.skipTest('WebEngine unavailable')
        self.app=QApplication.instance() or QApplication(['friday-phone-tests'])
        with tempfile.TemporaryDirectory() as directory,patch('core.workspace_models.providers',return_value=[]):
            root=Path(directory);engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],autostart=False)
            controller=Controller(root=root/'workspace',engine=engine);controller.start()
            view=QWebEngineView();view.resize(390,844)
            try:
                token=json.dumps(controller.server.token)
                html='''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{background:#060b16}</style><button id="m-workspace">FRIDAY</button><script>
                window.dropOnce=true;
                window.commandLog=[];
                window.FridayDashboard={workspaceRequest:async command=>{
                  window.commandLog.push(command.op);
                  const r=await fetch('/api/command',{method:'POST',headers:{'Content-Type':'application/json','X-FRIDAY-Token':TOKEN},body:JSON.stringify(command)});
                  const result=await r.json();
                  if(command.op==='submit'&&window.dropOnce){window.dropOnce=false;throw new Error('Yanıt kayboldu');}
                  return result;
                }};
                </script><script src="/command-center.js"></script>'''.replace('TOKEN',token)
                view.setHtml(html,QUrl(controller.url));view.show()
                self.wait(lambda:self.js(view,"typeof window.FridayCommandCenter!=='undefined'"))
                self.js(view,"localStorage.removeItem('friday.command.pending');document.querySelector('#m-workspace').click()")
                self.wait(lambda:self.js(view,"!!document.querySelector('#fc-task')&&!document.querySelector('#fc-task button').disabled"))
                for width,height in ((390,844),(844,390),(430,932),(932,430)):
                    view.resize(width,height);self.app.processEvents()
                    self.wait(lambda:self.js(view,'window.innerWidth')==width)
                    self.assertLessEqual(self.js(view,'document.documentElement.scrollWidth'),width+1)
                    self.assertLessEqual(self.js(view,"document.querySelector('#friday-command-center').getBoundingClientRect().right"),width)
                view.resize(390,844)
                self.js(view,"document.querySelector('#fc-prompt').value='Telefondan bir program hazırla';document.querySelector('#fc-role').value='kod';document.querySelector('#fc-task').requestSubmit()")
                self.wait(lambda:self.js(view,"!!document.querySelector('[data-fc=retry]')"))
                rows=controller.server.store.rows('SELECT id,payload FROM jobs')
                self.assertEqual(len(rows),1);self.assertTrue(json.loads(rows[0]['payload'])['project_id'])
                self.js(view,"document.querySelector('[data-fc=retry]').click()")
                self.wait(lambda:self.js(view,"!window.FridayCommandCenter.pending&&!!document.querySelector('[data-job]')"))
                self.assertEqual(len(controller.server.store.rows('SELECT id FROM jobs')),1)
                # A lost validation response must not permanently block later commands.
                self.js(view,"window.dropOnce=true;window.FridayCommandCenter.request('submit',{kind:'agent',payload:{prompt:''}}).catch(()=>document.querySelector('[data-fc=refresh]').click())")
                self.wait(lambda:self.js(view,"!!document.querySelector('[data-fc=retry]')"))
                self.js(view,"document.querySelector('[data-fc=retry]').click()")
                self.wait(lambda:self.js(view,"!window.FridayCommandCenter.pending&&!document.querySelector('[data-fc=retry]')"))
                self.assertEqual(len(controller.server.store.rows('SELECT id FROM jobs')),1)
                self.js(view,"document.querySelector('[data-job]').click()")
                self.wait(lambda:self.js(view,"document.querySelector('.fc-result').textContent.includes('queued')"))
                self.js(view,"document.querySelector('[data-tab=health]').click()")
                self.wait(lambda:self.js(view,"document.querySelector('.fc-body').textContent.includes('Canlı servis')"))
                self.assertIn('Yerel video',self.js(view,"document.querySelector('.fc-body').textContent"))
                self.assertIn('Son kontrol:',self.js(view,"document.querySelector('.fc-body').textContent"))
                self.js(view,"Object.defineProperty(navigator,'userAgent',{value:'iPhone',configurable:true});document.querySelector('[data-tab=health]').click()")
                self.wait(lambda:self.js(view,"!!document.querySelector('[data-fc-device]')"))
                self.assertIn('Ana Ekrana Ekle',self.js(view,"document.querySelector('[data-fc-device]').textContent"))
                self.assertIn('sürekli dinleme garantisi yoktur',self.js(view,"document.querySelector('[data-fc-device]').textContent"))
                self.assertEqual(len(controller.server.store.rows('SELECT id FROM jobs')),1)
                self.js(view,"document.querySelector('[data-tab=jobs]').click()")
                self.js(view,"document.querySelector('#fc-prompt').value='Kaybolmaması gereken taslak';window.commandLog=[];window.dispatchEvent(Object.assign(new Event('pageshow'),{persisted:true}))")
                self.wait(lambda:self.js(view,"window.commandLog.includes('status')"))
                self.wait(lambda:self.js(view,"document.querySelector('#fc-prompt').value==='Kaybolmaması gereken taslak'"))
                self.assertTrue(all(op in ('catalog','status') for op in self.js(view,"window.commandLog")))
                self.assertEqual(len(controller.server.store.rows('SELECT id FROM jobs')),1)
                until=time.monotonic()+.3
                while time.monotonic()<until:self.app.processEvents();time.sleep(.01)
                out=ROOT/'artifacts';out.mkdir(exist_ok=True)
                self.assertTrue(view.grab().save(str(out/'friday-phone-command-center.png')))
            finally:
                from PyQt6 import sip
                sip.delete(view.page());sip.delete(view);controller.stop();engine.close()
                until=time.monotonic()+.3
                while time.monotonic()<until:self.app.processEvents();time.sleep(.01)
