"""The former brain dock opens the real embedded FRIDAY laptop workspace."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX','1')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS','--disable-gpu --disable-dev-shm-usage')
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from PyQt6.QtCore import QCoreApplication,Qt
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtWidgets import QApplication
from gui.workspace_panel import WorkspacePanel,QWebEngineView
from core.workspace_service import Controller
from core.tasks.engine import TaskEngine
from memory import continuity

ROOT=Path(__file__).resolve().parents[1]


class SecondBrainUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(['friday-ui-tests'])

    def wait(self,condition,seconds=15):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            self.app.processEvents()
            if condition():return
            time.sleep(.01)
        self.fail('UI condition timed out')

    def js(self,panel,script):
        result=[];panel.view.page().runJavaScript(script,lambda value:result.append(value))
        self.wait(lambda:bool(result));return result[0]

    def test_native_dock_laptop_layout_routing_and_return(self):
        if QWebEngineView is None:self.skipTest('Qt WebEngine unavailable')
        from gui.window import MainWindow
        with tempfile.TemporaryDirectory() as directory,patch.object(continuity,'data_dir',return_value=Path(directory)/'continuity'),patch('core.workspace_models.providers',return_value=[]):
            root=Path(directory)
            engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],autostart=False)
            from integrations.workspace.engine.store import Store
            fixture=Store(root/'workspace',recover=False)
            for i in range(7):
                identifier=fixture.create_job('tts',{})
                fixture.update_job(identifier,'completed',result={'artifacts':[]})
            failed_job=fixture.create_job('transcribe',{})
            fixture.update_job(failed_job,'failed',error='Deşifre test hatası <diagnostic>')
            controller=Controller(root=root/'workspace',engine=engine)
            window=MainWindow('');window._close_setup();window._overlay.hide();window._ready=True;window._brain_controller=controller
            window._open_providers=Mock()
            try:
                window.resize(1366,768);window.show()
                self.wait(lambda:window._rose_home.isVisible() and window.hud.rose_dashboard)
                self.assertIs(window._brain_btn.parent(), window._rose_rail)
                self.assertIsNot(window._brain_btn.parent(), window._dock)
                self.assertFalse(window._drawer_btn.isVisible())
                window._brain_btn.click()
                panel=window._second_brain_panel
                self.assertIsInstance(panel,WorkspacePanel);self.assertIs(window._hud_cam_stack.currentWidget(),panel)
                self.assertFalse(panel.isWindow());self.assertIn('FRIDAY',window._brain_btn.toolTip())
                self.wait(lambda:not panel.busy and bool(controller.url))
                self.wait(lambda:self.js(panel,"typeof serviceReady!=='undefined' && serviceReady && document.body.classList.contains('friday-workspace')"))
                self.assertEqual(self.js(panel,"document.title"),'FRIDAY / Çalışma Merkezi')
                from PyQt6.QtGui import QStandardItemModel,QStandardItem
                from PyQt6.QtCore import QUrl
                sources=QStandardItemModel();sources.appendRow(QStandardItem('Test ekranı'))
                request=Mock();request.screensModel.return_value=sources;request.windowsModel.return_value=None
                with patch('PyQt6.QtWidgets.QInputDialog.getItem',return_value=('Ekran 1 · Test ekranı',False)):
                    panel.choose_capture(request)
                request.cancel.assert_called_once();request.selectScreen.assert_not_called()
                with patch('PyQt6.QtWidgets.QInputDialog.getItem',return_value=('Ekran 1 · Test ekranı',True)):
                    panel.choose_capture(request)
                request.selectScreen.assert_called_once()
                with patch.object(panel.view.page(),'setFeaturePermission') as permission,patch('PyQt6.QtWidgets.QMessageBox.question') as question:
                    from PyQt6.QtWebEngineCore import QWebEnginePage
                    panel.media_permission(QUrl('https://outside.invalid'),QWebEnginePage.Feature.MediaAudioCapture)
                    question.assert_not_called()
                    self.assertEqual(permission.call_args.args[-1],QWebEnginePage.PermissionPolicy.PermissionDeniedByUser)
                from gui.theme import C
                from PyQt6.QtGui import QColor
                color=QColor(C.BG)
                self.assertEqual(self.js(panel,"getComputedStyle(document.body).backgroundColor"),f'rgb({color.red()}, {color.green()}, {color.blue()})')
                self.assertEqual(self.js(panel,"document.querySelectorAll('[data-rose-mode]').length"),5)
                self.assertTrue(self.js(panel,"document.body.classList.contains('rose-studio')"))
                self.assertTrue(self.js(panel,"!!document.querySelector('.welcome h1 em') && !!document.querySelector('.welcome h1 br')"))
                for root, target in [('Sohbet','Hafıza'),('YouTube','Video Üret'),('Kod Asistanı','Kod Arenası'),('Görev Merkezi','Projeler'),('Modeller','Motorlar')]:
                    self.js(panel, f"document.querySelector('[data-rose-mode=\"{root}\"]').click()")
                    self.wait(lambda:self.js(panel,f"page==={target!r} || !!document.querySelector('[data-ref-page=\"{target}\"]')"))
                    self.js(panel,f"document.querySelector('[data-ref-page=\"{target}\"]').click()")
                    self.assertEqual(self.js(panel,'page'),target)
                self.js(panel,"navigate('Sohbet')")
                self.assertEqual(self.js(panel,"document.querySelectorAll('.nav-section').length"),0)
                self.assertEqual(self.js(panel,"document.querySelector('.welcome h1').textContent"),'Fikirlerin buradaçiçek açsın.')
                preview=ROOT/'artifacts';preview.mkdir(exist_ok=True)
                self.assertTrue(window.grab().save(str(preview/'friday-rose-workspace.png')))
                # Identical pages have one menu/palette destination; legacy
                # links still reach that canonical screen.
                destinations=self.js(panel,"Array.from(document.querySelectorAll('[data-ref-page]'),b=>b.dataset.refPage)")
                self.assertEqual(len(destinations),len(set(destinations)))
                self.assertNotIn('Ajanlar',destinations)
                self.js(panel,"navigate('Ajanlar')")
                self.assertEqual(self.js(panel,'page'),'Görev Merkezi')
                self.js(panel,"navigate('Sağlayıcılar')")
                self.assertEqual(self.js(panel,'page'),'Modeller')
                self.js(panel,"document.querySelector('#command-query').value='';drawCommands()")
                labels=self.js(panel,"Array.from(document.querySelectorAll('#command-results button'),b=>b.querySelector('small').textContent==='Sayfa'?b.querySelector('b').textContent:null).filter(Boolean)")
                self.assertEqual(len(labels),len(set(labels)))
                self.assertNotIn('Sağlayıcılar',labels)
                self.assertNotIn('Ajanlar',labels)
                for tab,target,selector in [('agents','Görev Merkezi','.reference-agent-grid'),('outputs','Üretimler','#production-files'),('models','Modeller','#friday-routing'),('memory','Hafıza','#memory')]:
                    self.js(panel,"window.FridayCommandCenter.open()")
                    self.wait(lambda:self.js(panel,"!!document.querySelector('#fc-task')&&!document.querySelector('#fc-task button').disabled"))
                    self.js(panel,f"document.querySelector('[data-tab={tab}]').click()")
                    self.assertTrue(self.js(panel,"document.querySelector('#friday-command-center').hidden"))
                    self.assertEqual(self.js(panel,'page'),target)
                    self.wait(lambda:self.js(panel,f"!!document.querySelector('{selector}')"))
                for width,height in ((1366,768),(1280,720)):
                    window.resize(width,height);self.app.processEvents()
                    self.js(panel,"navigate('Görev Merkezi')")
                    self.wait(lambda:self.js(panel,"document.querySelector('.reference-agent-grid')!==null"))
                    self.assertLessEqual(self.js(panel,'document.documentElement.scrollWidth'),self.js(panel,'window.innerWidth')+1)
                    self.js(panel,"navigate('Sağlayıcılar')")
                    self.wait(lambda:self.js(panel,"document.querySelector('#friday-routing')!==null"))
                    self.assertEqual(self.js(panel,"document.querySelectorAll('[data-friday-role]').length"),6)
                    self.assertTrue(self.js(panel,"document.querySelector('#content').getBoundingClientRect().bottom<=innerHeight+1"))
                    # Native mouse-wheel input must reach the actual scroll container.
                    from PyQt6.QtCore import QPointF,QPoint
                    from PyQt6.QtGui import QWheelEvent
                    self.js(panel,"document.querySelector('#content').scrollTop=0")
                    position=QPointF(200, int(panel.view.height()*.7))
                    wheel=QWheelEvent(position,QPointF(panel.view.mapToGlobal(position.toPoint())),QPoint(),QPoint(0,-360),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
                    self.app.sendEvent(panel.view.focusProxy() or panel.view,wheel)
                    self.wait(lambda:self.js(panel,"document.querySelector('#content').scrollTop>0"))
                    # The final model-routing control is reachable above the composer.
                    self.js(panel,"document.querySelector('#friday-routing button').scrollIntoView({block:'end'})")
                    self.assertTrue(self.js(panel,"(()=>{const r=document.querySelector('#friday-routing button').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight+1})()"))
                    self.assertLessEqual(self.js(panel,'document.documentElement.scrollWidth'),self.js(panel,'window.innerWidth')+1)
                self.js(panel,"navigate('Tartışma')")
                self.wait(lambda:self.js(panel,"document.querySelector('select#debate-model-a')!==null"))
                self.js(panel,"navigate('Kod Arenası')")
                self.wait(lambda:self.js(panel,"document.querySelector('select#arena-0')!==null"))
                self.js(panel,"navigate('Görev Merkezi');")
                self.wait(lambda:self.js(panel,"document.querySelector('.reference-agent-grid')!==null"))
                window.resize(1366,768);self.app.processEvents()
                until=time.monotonic()+.5
                while time.monotonic()<until:self.app.processEvents();time.sleep(.01)
                out=ROOT/'artifacts';out.mkdir(exist_ok=True)
                self.assertTrue(window.grab().save(str(out/'friday-workspace-laptop.png')))
                # A failed job's error must be visible after clicking its row,
                # even when the nested history list fills the viewport.
                self.js(panel,"document.querySelector('#task-history').open=true")
                selector=f'[data-reference-job=\"{failed_job}\"]'
                self.wait(lambda:self.js(panel,f"!!document.querySelector('{selector}')"))
                self.js(panel,f"document.querySelector('{selector}').scrollIntoView({{block:'start'}});document.querySelector('{selector}').click()")
                self.wait(lambda:self.js(panel,"!!document.querySelector('#job-detail .error')"))
                self.assertTrue(self.js(panel,"(()=>{const r=document.querySelector('#job-detail .error').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight+1})()"))
                self.assertEqual(self.js(panel,"document.querySelector('#job-detail .error').textContent"),'Deşifre test hatası <diagnostic>')
                self.assertEqual(self.js(panel,"document.activeElement.id"),'job-detail')
                # Polling refreshed details must not drag the person back down.
                fixture.update_job(failed_job,'failed',error='Güncel deşifre test hatası')
                self.js(panel,"document.querySelector('#content').scrollTop=0;loadJob()")
                self.wait(lambda:self.js(panel,"document.querySelector('#job-detail .error').textContent==='Güncel deşifre test hatası'"))
                self.assertEqual(self.js(panel,"document.querySelector('#content').scrollTop"),0)


                self.js(panel,"document.querySelector('#settings').click()")
                self.wait(lambda:window._open_providers.call_count==1)
                window._open_providers.assert_called_once()
                panel.back_requested.emit();self.assertIs(window._hud_cam_stack.currentWidget(),window.hud)
                self.assertFalse(window._brain_btn.isChecked());self.assertFalse(panel.timer.isActive())
                window._open_workspace_page('Video Üret')
                self.wait(lambda:self.js(panel,"page==='Video Üret'"))
                window._rose_home_btn.click()
                self.assertIs(window._hud_cam_stack.currentWidget(),window.hud)
            finally:
                controller.stop();engine.close();window.close()
                panel=window.__dict__.get('_second_brain_panel')
                if panel:panel.shutdown_webview()
                window.deleteLater();self.app.processEvents()
                until=time.monotonic()+.5
                while time.monotonic()<until:self.app.processEvents();time.sleep(.01)
