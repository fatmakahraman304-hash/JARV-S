"""FRIDAY lives in FRIDAY's center stack. All Qt work stays on the main thread."""
import json
import threading
from PyQt6.QtCore import Qt,QTimer,QUrl,pyqtSignal
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton
from gui.style import btn_css,px_font,DISPLAY_CSS,MONO_CSS
from gui.theme import C
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWebEngineCore import QWebEnginePage,QWebEngineProfile,QWebEngineSettings
except ImportError:
    QWebEngineView=None


class WorkspacePanel(QWidget):
    back_requested=pyqtSignal()
    completed=pyqtSignal(object)

    def __init__(self,window):
        super().__init__(window)
        from core.workspace_service import Controller, current, bind
        self.controller=window.__dict__.get('_brain_controller') or current() or Controller(getattr(window,'_application_player',None))
        if '_brain_controller' not in window.__dict__:
            window._brain_controller=self.controller
            bind(self.controller)
            from PyQt6.QtWidgets import QApplication
            QApplication.instance().aboutToQuit.connect(self.controller.stop)
        self.window=window;self.busy=False;self.view=None;self._palette=None
        self.setFont(px_font(14))
        self.setStyleSheet(f'color:{C.TEXT};background:{C.BG};')
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        header=QHBoxLayout();header.setContentsMargins(10,8,10,8)
        back=QPushButton('FRIDAY’a dön');back.setMinimumHeight(32);back.setStyleSheet(btn_css('dim'));back.clicked.connect(self.back_requested.emit);header.addWidget(back)
        title=QLabel('FRIDAY / Çalışma Merkezi');title.setFont(px_font(16));header.addWidget(title,1)
        settings=QPushButton('Motor ve Sağlayıcılar');settings.setMinimumHeight(32);settings.setStyleSheet(btn_css('primary'));settings.clicked.connect(window._open_providers);header.addWidget(settings)
        layout.addLayout(header)
        self.status=QLabel('Çalışma alanı hazırlanıyor…');self.status.setWordWrap(True);layout.addWidget(self.status)
        if QWebEngineView is not None:
            self.profile=QWebEngineProfile('friday-workspace',self)
            self.profile.setPersistentStoragePath(str(self.controller.root/'web-profile'))
            self.profile.setCachePath(str(self.controller.root/'web-cache'))
            self.view=QWebEngineView(self);self.view.setPage(QWebEnginePage(self.profile,self.view));layout.addWidget(self.view,1)
            page=self.view.page()
            page.settings().setAttribute(QWebEngineSettings.WebAttribute.ScreenCaptureEnabled,True)
            if hasattr(page,'desktopMediaRequested'):page.desktopMediaRequested.connect(self.choose_capture)
            page.featurePermissionRequested.connect(self.media_permission)
            self.view.loadFinished.connect(self.loaded)
            self.profile.downloadRequested.connect(self.download)
        else:
            self.status.setText('FRIDAY bu panelde çalışmak için PyQt6-WebEngine gerektiriyor. FRIDAY’in Windows bağımlılıklarını kurup yeniden başlat.')
        self.completed.connect(self.finished)
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(self.shutdown_webview)
        self.timer=QTimer(self);self.timer.setInterval(500);self.timer.timeout.connect(self.poll)

    def choose_capture(self,request):
        """The person chooses the source; never share a desktop automatically."""
        from PyQt6.QtWidgets import QInputDialog
        rows=[]
        for kind,model in (('Ekran',request.screensModel()),('Pencere',request.windowsModel())):
            if model is not None:
                for row in range(model.rowCount()):
                    index=model.index(row,0)
                    rows.append((f'{kind} {row+1} · {model.data(index,Qt.ItemDataRole.DisplayRole)}',kind,index))
        if not rows:request.cancel();return
        selected,accepted=QInputDialog.getItem(self,'Kaydedilecek kaynağı seç','Ekran veya pencere',[r[0] for r in rows],0,False)
        if not accepted:request.cancel();return
        _,kind,index=rows[[r[0] for r in rows].index(selected)]
        (request.selectScreen if kind=='Ekran' else request.selectWindow)(index)

    def media_permission(self,origin,feature):
        from PyQt6.QtWidgets import QMessageBox
        own=QUrl(self.controller.url)
        features=QWebEnginePage.Feature
        allowed={features.MediaAudioCapture,features.MediaVideoCapture,features.MediaAudioVideoCapture,
                 features.DesktopVideoCapture,features.DesktopAudioVideoCapture}
        local=origin.scheme()=='http' and origin.host()==own.host() and origin.port()==own.port()
        accepted=False
        if local and feature in allowed:
            accepted=QMessageBox.question(self,'FRIDAY medya izni','Bu işlem için mikrofon, kamera veya ekran erişimine izin verilsin mi?',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
        policy=QWebEnginePage.PermissionPolicy
        self.view.page().setFeaturePermission(origin,feature,policy.PermissionGrantedByUser if accepted else policy.PermissionDeniedByUser)

    def shutdown_webview(self):
        """The page must die before its private profile, on the Qt thread."""
        self.timer.stop()
        if self.view is not None:
            from PyQt6 import sip
            view,self.view=self.view,None
            sip.delete(view.page())
            sip.delete(view)
            sip.delete(self.profile)
            self.profile=None

    def download(self,item):
        from PyQt6.QtWidgets import QFileDialog
        path,_=QFileDialog.getSaveFileName(self,'Çıktıyı kaydet',item.downloadFileName())
        if path:
            from pathlib import Path
            item.setDownloadDirectory(str(Path(path).parent));item.setDownloadFileName(Path(path).name);item.accept()
        else: item.cancel()

    def start(self):
        if self.busy or self.controller.url or self.view is None:return
        self.busy=True
        def work():
            try: result={'url':self.controller.start()}
            except Exception as exc: result={'error':type(exc).__name__}
            try:self.completed.emit(result)
            except RuntimeError:pass
        threading.Thread(target=work,daemon=True,name='workspace-launch').start()

    def finished(self,result):
        self.busy=False
        if result.get('error'):
            self.status.setText('Çalışma alanı başlatılamadı · '+result['error']);return
        self.status.setText('Çalışma alanı yükleniyor…')
        if self.view:self.view.setUrl(QUrl(result['url']))

    def loaded(self,ok):
        self.status.setVisible(not ok)
        if not ok:self.status.setText('Çalışma alanı yüklenemedi. FRIDAY’i yeniden açıp tekrar dene.')
        self.apply_theme()

    def apply_theme(self):
        palette={key:getattr(C,key) for key in ('BG','PANEL','PANEL2','BORDER','PRI','PRI_DIM','ACC','GREEN','RED','TEXT','TEXT_DIM')}
        if self.view:
            self.view.page().runJavaScript('window.applyFridayTheme?.('+json.dumps(palette)+','+json.dumps(DISPLAY_CSS)+','+json.dumps(MONO_CSS)+');')
        self._palette=palette

    def poll(self):
        if self.controller.settings_requested.is_set():
            self.controller.settings_requested.clear();self.window._open_providers()
        if self._palette is None or any(getattr(C,k)!=v for k,v in self._palette.items()):self.apply_theme()

    def showEvent(self,event):
        super().showEvent(event);self.timer.start()
        if self.controller.url and self.view and self.view.url().isEmpty():self.finished({'url':self.controller.url})
        else:self.start()

    def hideEvent(self,event):
        self.timer.stop();super().hideEvent(event)
