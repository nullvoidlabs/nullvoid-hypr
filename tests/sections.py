"""Section append checks using only a disposable vault."""
import os
from pathlib import Path
import runpy
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"share/lib"))
with tempfile.TemporaryDirectory() as tmp:
    vault=Path(tmp)
    os.environ["HOME"]=tmp
    (vault/".obsidian").mkdir()
    p=runpy.run_path(str(root/"bin/nv-panel"),run_name="test")
    name=Path("Test.md")
    note=vault/name
    def put(text):
        note.write_bytes(text.encode())
        return p["read_sections"](vault,name)
    def add(text,body,expected,cont=True):
        original,sections=put(text)
        p["append_note"](vault,name,"",body,selection=(original,sections[0],cont))
        assert note.read_bytes()==expected.encode(),note.read_bytes()

    text,sections=put("---\n# metadata\n---\n# A\n~~~md\n## ignored\n~~~\n## Tasks\n- work\n# B\n## Tasks\n")
    assert len(sections)==4 and sections[1].caption!=sections[3].caption
    assert sections[1].prefix=="- "
    add("# List\n- tea\n\n## Sub\nKeep","milk\nsugar","# List\n- tea\n- milk\n- sugar\n\n## Sub\nKeep")
    add("## Tasks\r\n- [x] A\r\n## Next\r\n","B","## Tasks\r\n- [x] A\r\n- [ ] B\r\n## Next\r\n")
    add("# A\n9. Start","Next\nFinish","# A\n9. Start\n10. Next\n11. Finish\n")
    add("# A\n- First\n","- Second","# A\n- First\n- Second\n")
    add("# A\n- First\n","Paragraph","# A\n- First\n\nParagraph\n",False)
    add("# A\n# B\n","Hello","# A\nHello\n# B\n")
    add("# A","Hello","# A\nHello\n")
    add("# A\nOne  \n\n# B\nTwo","More","# A\nOne  \n\nMore\n\n# B\nTwo")
    text,sections=put("# Old\n- A\n")
    note.write_text("# Changed\n")
    try:
        p["append_note"](vault,name,"","B",selection=(text,sections[0],True))
        raise AssertionError("Expected stale section rejection")
    except p["SectionChanged"]:
        assert note.read_text()=="# Changed\n"
    today=p["daily_path"](vault)
    (vault/today).parent.mkdir(parents=True)
    (vault/today).write_text("## Tasks\n* call\n## Journal\n")
    text,sections=p["read_sections"](vault,today)
    p["append_note"](vault,today,"","reply",True,(text,sections[0],True))
    assert (vault/today).read_text()=="## Tasks\n* call\n* reply\n## Journal\n"
    assert not list(vault.rglob(".capture-*"))
    print("PASS heading index, middle inserts, lists, daily note and stale draft protection")

    def edit(path,index,new_body,daily=False):
        text,sections=p["read_sections"](vault,path)
        selection=(text,sections[index],False)
        p["append_note"](vault,path,"",new_body,daily,selection,editing=True)

    source="# Work\r\n## Tasks\r\n- [ ] One\r\n- [x] Two\r\n\r\n### Child\r\nKeep\r\n## Tasks\r\nDifferent"
    text,sections=put(source)
    assert p["section_body"](text,sections[1])=="- [ ] One\n- [x] Two"
    edit(name,1,"- [x] One\n- [ ] Changed")
    assert note.read_bytes()==source.replace("[ ] One","[x] One").replace("[x] Two","[ ] Changed").encode()
    edit(name,3,"New last line")
    assert note.read_bytes().endswith(b"## Tasks\r\nNew last line")
    edit(today,0,"* call back",True)
    assert (vault/today).read_text()=="## Tasks\n* call back\n## Journal\n"
    put("# Empty\n## Next\nKeep\n")
    edit(name,0,"Hello")
    assert note.read_text()=="# Empty\nHello\n## Next\nKeep\n"
    text,sections=put("# Heading\nOld\n")
    note.write_text("# Heading\nExternal\n")
    for body,selection in [("Modified",(text,sections[0],False)),("Modified",None),("",(text,sections[0],False))]:
        try:
            p["append_note"](vault,name,"",body,selection=selection,editing=True)
            raise AssertionError("Unexpected section replacement")
        except ValueError:
            assert note.read_text()=="# Heading\nExternal\n"
    print("PASS direct section edits, tasks, duplicate headings, CRLF, daily notes and conflict handling")
