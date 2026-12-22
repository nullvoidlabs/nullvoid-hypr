"""Run with python3 -B tests/notification_links.py. Uses only synthetic data."""
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch
from urllib.parse import unquote

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"share/lib"))
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    vault=base/"My Vault"
    (vault/".obsidian").mkdir(parents=True)
    os.environ.update(HOME=tmp,XDG_RUNTIME_DIR=tmp,CODEX_HOME=tmp,NULLVOID_VAULT=str(vault))
    panel=runpy.run_path(str(root/"bin/nv-panel"),run_name="test")
    action=panel["history_action"]
    index=panel["conversation_links"]
    assert index()=={}
    thread="12345678-1234-4567-8910-123456789012"
    db=sqlite3.connect(base/"state_5.sqlite")
    db.execute("create table threads (id, name, archived)")
    db.execute("insert into threads values (?,?,0)",(thread,"Planning & design"))
    db.commit()
    chat=dict(desktop_entry="chatgpt",summary="Planning &amp; design")
    assert action(chat,{},index())==("Open conversation",["xdg-open","codex://threads/"+thread])
    assert action(dict(chat,summary="Planning"),{},index())[1] is None
    db.execute("insert into threads values (?,?,0)",("0"+thread[1:],"Planning & design"))
    db.commit()
    app=Mock()
    app.get_display_name.return_value="ChatGPT"
    assert action(chat,{"chatgpt":app},index())[1] is app
    db.close()

    save=panel["save_note"]
    save(vault,".","Café & tea","First")
    duplicate=save(vault,".","Café & tea","Second")
    assert duplicate.name.endswith(" (2).md")
    today=panel["daily_path"](vault)
    (vault/today).parent.mkdir(parents=True)
    panel["append_note"](vault,today,"","Daily",True)
    panel["append_note"](vault,duplicate.relative_to(vault),"","Append")
    for path,new in [(duplicate,True),(duplicate,False),(vault/today,False)]:
        with patch.object(panel["nv"],"spawn",return_value=123) as spawn:
            panel["notify_note"](path,new)
            _,_,token,title=spawn.call_args.args[0]
            item=dict(app_name="NullVoid",summary=title,category="nullvoid.note."+token)
            label,argv=action(item,{})
            assert label=="Open note" and argv[0]=="xdg-open"
            assert unquote(argv[1])=="obsidian://open?path="+str(path)
            with patch.object(panel["nv"],"run",return_value=subprocess.CompletedProcess([],0,"default\n")):
                panel["note_popup"](token,title)
                spawn.assert_called_with(argv)
    outside=base/"outside.md"
    outside.touch()
    (panel["note_store"]()/token).write_text("../outside.md")
    assert action(item,{})[1] is None
    assert not panel["note_link"]("../invalid")
    print("PASS conversation links, duplicate fallback, note links, daily, popup and path checks")
