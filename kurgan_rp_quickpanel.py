# -*- coding: utf-8 -*-
"""Kurgan RP QuickPanel — Qt edition. Windows 10/11, PySide6."""
import os, sys, json, time, threading, traceback
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal, QObject, QPoint
from PySide6.QtGui import QFont, QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QLineEdit, QTextEdit, QListWidget, QListWidgetItem, QVBoxLayout, QHBoxLayout, QGridLayout,
    QStackedWidget, QDialog, QFormLayout, QComboBox, QCheckBox, QMessageBox, QFileDialog,
    QScrollArea, QSplitter, QToolButton, QGraphicsDropShadowEffect)

APP='KurganQuickPanel'; VERSION='2.0.0'
ROOT=Path(os.environ.get('APPDATA') or Path.home())/APP
DATA=ROOT/'data.json'; LOG=ROOT/'error.log'
DEFAULT_SETTINGS={'hotkey':'f6','stop_hotkey':'f7','chat_key':'t','open_chat':True,'open_delay':0.15,'paste_delay':0.10,'line_pause':1.6,'auto_enter':True,'hide_after':True,'method':'paste','accent':'#8955FF','opacity':0.97}
SEED_CATS=['Основные команды','Транспорт','RP действия','Объявления / P.R.O.','Больница','Админ ответы']
SEED_ITEMS=[
 {'title':'Общее меню','text':'/mm','cat':'Основные команды','desc':'Открыть меню сервера','pin':True},
 {'title':'Навигатор','text':'/gps','cat':'Основные команды','desc':'Открыть GPS','pin':True},
 {'title':'Объявление','text':'/ad','cat':'Объявления / P.R.O.','desc':'Подать объявление','pin':True},
 {'title':'Анимации','text':'/anim','cat':'RP действия','desc':'Список анимаций'},
 {'title':'RP действие','text':'/me','cat':'RP действия','desc':'Действие персонажа'},
 {'title':'Личный транспорт','text':'/cars','cat':'Транспорт','desc':'Список автомобилей'},
 {'title':'Двигатель','text':'/en','cat':'Транспорт','desc':'Завести или заглушить двигатель'},
 {'title':'Аптечка','text':'/healme','cat':'Больница','desc':'Использовать аптечку'},
]

def load_data():
 ROOT.mkdir(parents=True,exist_ok=True)
 try: d=json.loads(DATA.read_text('utf-8')) if DATA.exists() else {}
 except Exception:
  try: DATA.rename(DATA.with_suffix('.broken.json'))
  except Exception: pass
  d={}
 s=dict(DEFAULT_SETTINGS); s.update(d.get('settings') or {})
 cats=d.get('cats') if isinstance(d.get('cats'),list) else list(SEED_CATS)
 items=d.get('items') if isinstance(d.get('items'),list) else [dict(x) for x in SEED_ITEMS]
 for it in items:
  for k,v in {'title':'Без названия','text':'','cat':'Прочее','desc':'','pin':False,'uses':0,'enter':None}.items(): it.setdefault(k,v)
  if it['cat'] not in cats: cats.append(it['cat'])
 return {'settings':s,'cats':cats,'items':items}
def save_data(d):
 ROOT.mkdir(parents=True,exist_ok=True); tmp=DATA.with_suffix('.tmp')
 tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),'utf-8'); tmp.replace(DATA)

def style():
 return '''QWidget{background:#0B0A11;color:#F4F1FA;font-family:'Segoe UI';font-size:10pt}
 QFrame#side{background:#11101A;border-right:1px solid #282238} QFrame#card{background:#171522;border:1px solid #29243B;border-radius:16px}
 QLabel#muted{color:#A49BBE} QLabel#brand{font-size:19pt;font-weight:800} QLabel#section{font-size:15pt;font-weight:700}
 QPushButton{background:#1B1829;border:1px solid #302944;border-radius:10px;padding:9px 13px;color:#EEEAF7}
 QPushButton:hover{border:1px solid #8955FF;background:#28203E} QPushButton#active{background:#39245F;border:1px solid #A879FF;color:white;font-weight:700}
 QPushButton#primary{background:#8955FF;border:1px solid #A77AFF;color:white;font-weight:700}
 QLineEdit,QTextEdit,QComboBox{background:#12101C;border:1px solid #332B48;border-radius:10px;padding:9px;color:#F4F1FA;selection-background-color:#8955FF}
 QListWidget{background:transparent;border:0;outline:0} QListWidget::item{background:#171522;border:1px solid #29243B;border-radius:10px;padding:11px;margin:3px} QListWidget::item:selected{background:#2A2041;border:1px solid #8955FF}
 QScrollArea{border:0} QCheckBox{spacing:8px}'''

class Bus(QObject):
 toggle=Signal(); stop=Signal()
class Editor(QDialog):
 def __init__(self,parent,data,item=None):
  super().__init__(parent); self.setWindowTitle('Запись'); self.setMinimumWidth(460); self.data=data; self.item=item
  f=QFormLayout(self); self.title=QLineEdit(item.get('title','') if item else ''); self.cat=QComboBox(); self.cat.setEditable(True); self.cat.addItems(data['cats']); self.text=QTextEdit(item.get('text','') if item else ''); self.text.setMinimumHeight(130); self.desc=QLineEdit(item.get('desc','') if item else ''); self.pin=QCheckBox('Закрепить в меню F6'); self.pin.setChecked(bool(item and item.get('pin')))
  if item: self.cat.setCurrentText(item.get('cat',''))
  f.addRow('Название',self.title); f.addRow('Категория',self.cat); f.addRow('Описание',self.desc); f.addRow('Текст для вставки',self.text); f.addRow('',self.pin)
  row=QHBoxLayout(); ok=QPushButton('Сохранить'); ok.setObjectName('primary'); no=QPushButton('Отмена'); row.addWidget(ok); row.addWidget(no); f.addRow(row); ok.clicked.connect(self.accept); no.clicked.connect(self.reject)
 def value(self): return {'title':self.title.text().strip() or 'Без названия','cat':self.cat.currentText().strip() or 'Прочее','desc':self.desc.text().strip(),'text':self.text.toPlainText(),'pin':self.pin.isChecked(),'uses':self.item.get('uses',0) if self.item else 0,'enter':self.item.get('enter') if self.item else None}

class Overlay(QWidget):
 def __init__(self,app):
  super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
  self.app=app; self.setAttribute(Qt.WA_ShowWithoutActivating,True); self.setFixedWidth(390); self.setStyleSheet('QWidget{background:#100E19;border:1px solid #8955FF;border-radius:18px}')
  lay=QVBoxLayout(self); lay.setContentsMargins(15,13,15,13); head=QHBoxLayout(); logo=QLabel('◆  Kurgan RP'); logo.setStyleSheet('font-size:15pt;font-weight:800;color:#B58CFF;border:0'); head.addWidget(logo); head.addStretch(); x=QPushButton('×'); x.setFixedWidth(34); x.clicked.connect(self.hide); head.addWidget(x); lay.addLayout(head)
  self.search=QLineEdit(); self.search.setPlaceholderText('Поиск команд и биндеров…'); self.search.textChanged.connect(self.refresh); lay.addWidget(self.search)
  self.list=QListWidget(); self.list.itemActivated.connect(self.pick); lay.addWidget(self.list); foot=QLabel('Выбрать: Enter     Закрыть: F6'); foot.setObjectName('muted'); foot.setAlignment(Qt.AlignCenter); lay.addWidget(foot); self.refresh()
 def refresh(self):
  self.list.clear(); q=self.search.text().lower()
  for it in self.app.data['items']:
   if (it.get('pin') or q) and (not q or q in (it['title']+' '+it['text']+' '+it['cat']+' '+it['desc']).lower()):
    w=QListWidgetItem('★  '+it['title']+'    · '+it['cat']); w.setData(Qt.UserRole,it); self.list.addItem(w)
  if not self.list.count():
   for c in self.app.data['cats']:
    if q in c.lower(): self.list.addItem(QListWidgetItem('▣  '+c))
 def pick(self,w):
  it=w.data(Qt.UserRole)
  if it: self.app.send(it)
  else:
   cat=w.text().replace('▣  ',''); self.search.setText(cat)
 def showEvent(self,e):
  self.search.clear(); self.refresh(); super().showEvent(e)

class Main(QMainWindow):
 def __init__(self):
  super().__init__(); self.data=load_data(); self.bus=Bus(); self.bus.toggle.connect(self.toggle_overlay); self.bus.stop.connect(self.stop_send); self.sending=False; self.cancel=threading.Event(); self.setWindowTitle('Kurgan RP QuickPanel'); self.resize(1160,760); self.setMinimumSize(980,650); self.setStyleSheet(style())
  try: self.setWindowIcon(QIcon(str(Path(__file__).with_name('icon.ico'))))
  except Exception: pass
  root=QWidget(); self.setCentralWidget(root); h=QHBoxLayout(root); h.setContentsMargins(0,0,0,0); h.setSpacing(0)
  side=QFrame(); side.setObjectName('side'); side.setFixedWidth(225); sl=QVBoxLayout(side); sl.setContentsMargins(18,25,18,18); logo=QLabel('KURGAN RP'); logo.setObjectName('brand'); sl.addWidget(logo); sub=QLabel('QuickPanel  ·  v'+VERSION); sub.setObjectName('muted'); sl.addWidget(sub); sl.addSpacing(28)
  self.stack=QStackedWidget(); self.nav=[]
  for name in ['Главная','Редактор','Настройки','О программе']:
   b=QPushButton('⌂   '+name if name=='Главная' else ('▤   '+name if name=='Редактор' else ('⚙   '+name if name=='Настройки' else 'ⓘ   '+name))); b.clicked.connect(lambda _,n=name:self.go(n)); sl.addWidget(b); self.nav.append((name,b))
  sl.addStretch(); status=QLabel('●  Готов к запуску\nF6 — быстрое меню'); status.setObjectName('muted'); sl.addWidget(status); h.addWidget(side); h.addWidget(self.stack,1)
  self.pages={}; self.build_home(); self.build_editor(); self.build_settings(); self.build_about(); self.go('Главная')
  self.overlay=Overlay(self); self.install_hotkeys(); self.refresh_all()
 def page(self):
  w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(30,26,30,24); l.setSpacing(15); self.stack.addWidget(w); return w,l
 def build_home(self):
  w,l=self.page(); self.pages['Главная']=w; top=QHBoxLayout(); title=QLabel('Панель управления'); title.setObjectName('brand'); top.addWidget(title); top.addStretch(); self.global_search=QLineEdit(); self.global_search.setPlaceholderText('⌕  Поиск по всем записям…'); self.global_search.setFixedWidth(330); self.global_search.textChanged.connect(self.refresh_home); top.addWidget(self.global_search); l.addLayout(top)
  banner=QFrame(); banner.setObjectName('card'); bl=QVBoxLayout(banner); bl.setContentsMargins(22,18,22,18); a=QLabel('KURGAN RP  /  QUICKPANEL'); a.setStyleSheet('font-size:22pt;font-weight:800;color:#C19AFF;border:0'); bl.addWidget(a); t=QLabel('Команды, биндеры и RP-тексты — в одном месте'); t.setObjectName('muted'); bl.addWidget(t); l.addWidget(banner)
  stats=QHBoxLayout(); self.statlabels=[]
  for caption in ['Закреплённые','Всего записей','Категорий']:
   c=QFrame(); c.setObjectName('card'); cl=QVBoxLayout(c); lab=QLabel('0'); lab.setStyleSheet('font-size:23pt;font-weight:800;color:#B58CFF;border:0'); cap=QLabel(caption); cap.setObjectName('muted'); cl.addWidget(lab); cl.addWidget(cap); stats.addWidget(c); self.statlabels.append(lab)
  l.addLayout(stats); l.addWidget(self.heading('Чаще всего используешь'))
  self.popular=QHBoxLayout(); l.addLayout(self.popular); l.addWidget(self.heading('Категории'))
  self.catgrid=QGridLayout(); self.catgrid.setSpacing(10); l.addLayout(self.catgrid); l.addStretch()
 def heading(self,s):
  x=QLabel(s); x.setObjectName('section'); return x
 def build_editor(self):
  w,l=self.page(); self.pages['Редактор']=w; top=QHBoxLayout(); top.addWidget(self.heading('Редактор записей')); top.addStretch(); self.edsearch=QLineEdit(); self.edsearch.setPlaceholderText('Найти запись…'); self.edsearch.textChanged.connect(self.refresh_editor); top.addWidget(self.edsearch); l.addLayout(top)
  row=QHBoxLayout(); self.itemslist=QListWidget(); self.itemslist.setMinimumWidth(360); self.itemslist.currentItemChanged.connect(self.select_item); row.addWidget(self.itemslist,1)
  panel=QFrame(); panel.setObjectName('card'); pl=QVBoxLayout(panel); self.edit_title=QLineEdit(); self.edit_cat=QComboBox(); self.edit_cat.setEditable(True); self.edit_desc=QLineEdit(); self.edit_text=QTextEdit(); self.edit_text.setMinimumHeight(260); self.edit_pin=QCheckBox('Закрепить в меню F6')
  for lab,widget in [('Название',self.edit_title),('Категория',self.edit_cat),('Описание',self.edit_desc),('Текст',self.edit_text)]: pl.addWidget(QLabel(lab)); pl.addWidget(widget)
  pl.addWidget(self.edit_pin); buttons=QHBoxLayout(); add=QPushButton('+ Новая'); add.clicked.connect(self.new_item); save=QPushButton('Сохранить'); save.setObjectName('primary'); save.clicked.connect(self.save_item); delete=QPushButton('Удалить'); delete.clicked.connect(self.delete_item); buttons.addWidget(add); buttons.addWidget(save); buttons.addWidget(delete); pl.addLayout(buttons); row.addWidget(panel,2); l.addLayout(row)
 def build_settings(self):
  w,l=self.page(); self.pages['Настройки']=w; l.addWidget(self.heading('Настройки')); form=QFormLayout(); self.hk=QLineEdit(self.data['settings'].get('hotkey','f6')); self.ck=QLineEdit(self.data['settings'].get('chat_key','t')); self.auto=QCheckBox('Нажимать Enter после вставки'); self.auto.setChecked(self.data['settings'].get('auto_enter',True)); self.hideafter=QCheckBox('Скрывать меню после выбора'); self.hideafter.setChecked(self.data['settings'].get('hide_after',True)); form.addRow('Горячая клавиша меню',self.hk); form.addRow('Клавиша чата',self.ck); form.addRow('',self.auto); form.addRow('',self.hideafter); l.addLayout(form); b=QPushButton('Сохранить настройки'); b.setObjectName('primary'); b.clicked.connect(self.save_settings); l.addWidget(b); l.addStretch()
 def build_about(self):
  w,l=self.page(); self.pages['О программе']=w; l.addWidget(self.heading('Kurgan RP QuickPanel')); x=QLabel('Версия '+VERSION+'\nНастольная оболочка на PySide6.\nДанные хранятся локально в %APPDATA%\\KurganQuickPanel\\data.json.'); x.setObjectName('muted'); l.addWidget(x); b=QPushButton('Экспортировать данные'); b.clicked.connect(self.export_data); l.addWidget(b); b2=QPushButton('Импортировать данные'); b2.clicked.connect(self.import_data); l.addWidget(b2); l.addStretch()
 def go(self,name):
  self.stack.setCurrentWidget(self.pages[name]);
  for n,b in self.nav: b.setObjectName('active' if n==name else ''); b.style().unpolish(b); b.style().polish(b)
  if name=='Редактор': self.refresh_editor()
 def refresh_all(self): self.refresh_home(); self.refresh_editor(); self.overlay.refresh()
 def refresh_home(self):
  for lab,val in zip(self.statlabels,[sum(bool(i.get('pin')) for i in self.data['items']),len(self.data['items']),len(self.data['cats'])]): lab.setText(str(val))
  while self.popular.count(): item=self.popular.takeAt(0); item.widget().deleteLater() if item.widget() else None
  for it in sorted(self.data['items'],key=lambda x:x.get('uses',0),reverse=True)[:4]:
   b=QPushButton(it['title']+'\n'+it['text'].splitlines()[0][:24]); b.setMinimumHeight(68); b.clicked.connect(lambda _,x=it:self.send(x)); self.popular.addWidget(b)
  while self.catgrid.count(): item=self.catgrid.takeAt(0); item.widget().deleteLater() if item.widget() else None
  q=self.global_search.text().lower()
  for idx,cat in enumerate(self.data['cats']):
   matches=[i for i in self.data['items'] if i['cat']==cat and (not q or q in (i['title']+' '+i['text']+' '+i.get('desc','')).lower())]
   if not matches and q: continue
   b=QPushButton('▣  '+cat+'\n'+str(len(matches))+' записей'); b.setMinimumHeight(68); b.clicked.connect(lambda _,c=cat:self.open_category(c)); self.catgrid.addWidget(b,idx//2,idx%2)
 def open_category(self,c): self.go('Редактор'); self.edsearch.setText(c)
 def refresh_editor(self):
  if not hasattr(self,'itemslist'): return
  q=self.edsearch.text().lower(); self.itemslist.clear()
  for it in self.data['items']:
   if q and q not in (it['title']+' '+it['text']+' '+it['cat']+' '+it.get('desc','')).lower(): continue
   w=QListWidgetItem(('★  ' if it.get('pin') else '')+it['title']+'  ·  '+it['cat']); w.setData(Qt.UserRole,it); self.itemslist.addItem(w)
 def select_item(self,cur,old):
  if not cur:return
  it=cur.data(Qt.UserRole); self.edit_title.setText(it['title']); self.edit_cat.clear(); self.edit_cat.addItems(self.data['cats']); self.edit_cat.setCurrentText(it['cat']); self.edit_desc.setText(it.get('desc','')); self.edit_text.setPlainText(it['text']); self.edit_pin.setChecked(bool(it.get('pin')))
 def current_item(self):
  w=self.itemslist.currentItem(); return w.data(Qt.UserRole) if w else None
 def new_item(self):
  d=Editor(self,self.data)
  if d.exec():
   it=d.value(); self.data['items'].append(it)
   if it['cat'] not in self.data['cats']: self.data['cats'].append(it['cat'])
   self.persist(); self.refresh_all()
 def save_item(self):
  old=self.current_item()
  if not old:return
  old.update(title=self.edit_title.text().strip() or 'Без названия',cat=self.edit_cat.currentText().strip() or 'Прочее',desc=self.edit_desc.text().strip(),text=self.edit_text.toPlainText(),pin=self.edit_pin.isChecked())
  if old['cat'] not in self.data['cats']: self.data['cats'].append(old['cat'])
  self.persist(); self.refresh_all()
 def delete_item(self):
  it=self.current_item()
  if it and QMessageBox.question(self,'Удалить','Удалить запись «'+it['title']+'»?')==QMessageBox.Yes:
   self.data['items'].remove(it); self.persist(); self.refresh_all()
 def save_settings(self):
  self.data['settings'].update(hotkey=self.hk.text().strip().lower() or 'f6',chat_key=self.ck.text().strip() or 't',auto_enter=self.auto.isChecked(),hide_after=self.hideafter.isChecked()); self.persist(); self.install_hotkeys(); QMessageBox.information(self,'Настройки','Сохранено')
 def persist(self): save_data(self.data); self.refresh_all()
 def export_data(self):
  p,_=QFileDialog.getSaveFileName(self,'Экспорт данных','kurgan_quickpanel.json','JSON (*.json)')
  if p: Path(p).write_text(json.dumps(self.data,ensure_ascii=False,indent=2),'utf-8')
 def import_data(self):
  p,_=QFileDialog.getOpenFileName(self,'Импорт данных','','JSON (*.json)')
  if p:
   try:
    d=json.loads(Path(p).read_text('utf-8')); assert isinstance(d.get('items'),list) and isinstance(d.get('cats'),list); self.data=d; merged=dict(DEFAULT_SETTINGS); merged.update(self.data.get('settings') or {}); self.data['settings']=merged; self.persist()
   except Exception as e: QMessageBox.warning(self,'Импорт',str(e))
 def install_hotkeys(self):
  try:
   import keyboard
   if getattr(self,'hk_handles',None):
    for h in self.hk_handles: keyboard.remove_hotkey(h)
   self.hk_handles=[keyboard.add_hotkey(self.data['settings'].get('hotkey','f6'),lambda:self.bus.toggle.emit()),keyboard.add_hotkey(self.data['settings'].get('stop_hotkey','f7'),lambda:self.bus.stop.emit())]
  except Exception: self.hk_handles=[]
 def toggle_overlay(self):
  if self.overlay.isVisible(): self.overlay.hide()
  else:
   screen=QApplication.primaryScreen().availableGeometry(); self.overlay.move(screen.center()-QPoint(self.overlay.width()//2,self.overlay.height()//2)); self.overlay.show(); self.overlay.raise_()
 def send(self,it):
  if self.sending:return
  it['uses']=int(it.get('uses',0))+1; save_data(self.data); self.refresh_home()
  if self.data['settings'].get('hide_after',True): self.overlay.hide()
  lines=[x for x in it['text'].splitlines() if x.strip()]
  if not lines:return
  self.cancel.clear(); self.sending=True
  threading.Thread(target=self.worker,args=(lines,),daemon=True).start()
 def worker(self,lines):
  try:
   import keyboard
   import pyperclip
   s=self.data['settings']; time.sleep(.25)
   for i,raw in enumerate(lines):
    if self.cancel.is_set():break
    no_enter=raw.startswith('~'); line=raw[1:] if no_enter else raw
    if s.get('open_chat',True): keyboard.send(s.get('chat_key','t')); time.sleep(float(s.get('open_delay',.15)))
    if s.get('method','paste')=='type': keyboard.write(line,delay=.004)
    else: pyperclip.copy(line); keyboard.send('ctrl+v')
    time.sleep(float(s.get('paste_delay',.1)))
    if s.get('auto_enter',True) and not no_enter: keyboard.send('enter')
    if i<len(lines)-1: time.sleep(float(s.get('line_pause',1.6)))
  except Exception:
   ROOT.mkdir(parents=True,exist_ok=True); LOG.write_text(traceback.format_exc(),'utf-8')
  finally:self.sending=False
 def stop_send(self): self.cancel.set()
 def closeEvent(self,e):
  self.overlay.hide()
  try:
   import keyboard
   for h in getattr(self,'hk_handles',[]): keyboard.remove_hotkey(h)
  except Exception: pass
  e.accept()

def main():
 app=QApplication(sys.argv); app.setApplicationName('Kurgan RP QuickPanel'); win=Main(); win.show(); sys.exit(app.exec())
if __name__=='__main__':
 try: main()
 except Exception:
  ROOT.mkdir(parents=True,exist_ok=True); LOG.write_text(traceback.format_exc(),'utf-8')
  raise
