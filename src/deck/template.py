"""The empty presentation: theme, plus one layout for the cover and one for content.

Titles, tracker, source and page number live in the layouts, as placeholders,
so the deck behaves like one made by hand: change the layout and every slide
follows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.presentation import Presentation as PresentationFile
from pptx.slide import SlideLayout
from pptx.util import Emu

from src.deck import theme
from src.deck.theme import Box, Color, xml_slot

TRACKER_IDX = 20
SOURCE_IDX = 21
_NS = nsdecls("a", "p", "r")
_FOOTER_TYPES = {
    PP_PLACEHOLDER.DATE,
    PP_PLACEHOLDER.FOOTER,
    PP_PLACEHOLDER.SLIDE_NUMBER,
}


@dataclass(frozen=True)
class Template:
    file: PresentationFile
    cover: SlideLayout
    content: SlideLayout


def emu(inches: float) -> Emu:
    return Emu(round(inches * 914400))


def new_template() -> Template:
    file = Presentation()
    file.slide_width, file.slide_height = emu(theme.SLIDE_W), emu(theme.SLIDE_H)
    _apply_theme(file)
    layouts = {layout.name: layout for layout in file.slide_layouts}
    for name, layout in layouts.items():
        if name not in ("Title Slide", "Title Only"):
            file.slide_layouts.remove(layout)
    cover, content = layouts["Title Slide"], layouts["Title Only"]
    for holder in (file.slide_master, cover, content):
        for shape in list(holder.placeholders):
            if shape.placeholder_format.type in _FOOTER_TYPES:
                shape._element.getparent().remove(shape._element)
    _design_cover(cover)
    _design_content(content)
    return Template(file, cover, content)


def _apply_theme(file: PresentationFile) -> None:
    master = file.slide_master
    part = master.part.part_related_by(RT.THEME)
    slots = "".join(
        f'<a:{slot}><a:srgbClr val="{value}"/></a:{slot}>' for slot, value in theme.PALETTE.items()
    )
    xml = part.blob.decode("utf-8")
    for pattern, replacement in (
        (
            r"(?s)<a:clrScheme.*?</a:clrScheme>",
            f'<a:clrScheme name="{theme.THEME_NAME}">{slots}</a:clrScheme>',
        ),
        (r'(<a:majorFont>\s*<a:latin typeface=")[^"]*', rf"\g<1>{theme.TITLE_FONT}"),
        (r'(<a:minorFont>\s*<a:latin typeface=")[^"]*', rf"\g<1>{theme.BODY_FONT}"),
        (r'(<a:theme [^>]*name=")[^"]*', rf"\g<1>{theme.THEME_NAME}"),
    ):
        xml, found = re.subn(pattern, replacement, xml, count=1)
        if not found:
            raise RuntimeError(f"python-pptx's default theme changed: {pattern} not found")
    part._blob = xml.encode("utf-8")

    title = master._element.find(qn("p:txStyles")).find(qn("p:titleStyle")).find(qn("a:lvl1pPr"))
    title.set("algn", "l")
    font = title.find(qn("a:defRPr"))
    font.set("sz", str(round(theme.TITLE_SIZE * 100)))
    font.set("b", "0")
    fill = font.find(qn("a:solidFill"))
    fill.clear()
    etree.SubElement(fill, qn("a:schemeClr")).set("val", xml_slot(Color.TITLE))


def _design_cover(layout: SlideLayout) -> None:
    frame = layout._element.find(qn("p:cSld"))
    frame.set("name", "Capa")
    frame.insert(
        0,
        parse_xml(
            f'<p:bg {_NS}><p:bgPr><a:solidFill><a:schemeClr val="{xml_slot(Color.TITLE)}"/>'
            "</a:solidFill><a:effectLst/></p:bgPr></p:bg>"
        ),
    )
    for shape in layout.placeholders:
        is_title = shape.placeholder_format.type in (
            PP_PLACEHOLDER.TITLE,
            PP_PLACEHOLDER.CENTER_TITLE,
        )
        _place(shape, theme.COVER_TITLE if is_title else theme.COVER_SUBTITLE)
        body = shape.text_frame._txBody
        _plain_body(body.find(qn("a:bodyPr")), anchor="b" if is_title else "t")
        styles = body.find(qn("a:lstStyle"))
        styles.clear()
        size = theme.COVER_TITLE_SIZE if is_title else theme.COVER_SUBTITLE_SIZE
        styles.append(
            parse_xml(
                f'<a:lvl1pPr {_NS} marL="0" indent="0" algn="l"><a:buNone/>'
                f'<a:defRPr sz="{round(size * 100)}"><a:solidFill>'
                f'<a:schemeClr val="{xml_slot(Color.WHITE)}"/></a:solidFill></a:defRPr></a:lvl1pPr>'
            )
        )


def _design_content(layout: SlideLayout) -> None:
    layout._element.find(qn("p:cSld")).set("name", "Título de ação e conteúdo")
    title = layout.placeholders[0]
    _place(title, theme.TITLE)
    _plain_body(title.text_frame._txBody.find(qn("a:bodyPr")), anchor="t")
    shapes = layout.shapes._spTree
    shapes.append(
        _placeholder(TRACKER_IDX, "Rastreador", theme.TRACKER, color=Color.PRIMARY, bold=True)
    )
    shapes.append(_placeholder(SOURCE_IDX, "Fonte e notas", theme.FOOTER, color=Color.MUTED))
    shapes.append(_page_number())


def _place(shape: Any, box: Box) -> None:
    for side, value in (("left", box.x), ("top", box.y), ("width", box.w), ("height", box.h)):
        setattr(shape, side, emu(value))


def _plain_body(body: etree._Element, *, anchor: str) -> None:
    """No inner margins and no autofit: the engine has already measured the text."""
    for child in list(body):
        body.remove(child)
    for side in ("lIns", "tIns", "rIns", "bIns"):
        body.set(side, "0")
    body.set("anchor", anchor)
    etree.SubElement(body, qn("a:noAutofit"))


def _geometry(box: Box) -> str:
    return (
        f'<a:xfrm><a:off x="{emu(box.x)}" y="{emu(box.y)}"/>'
        f'<a:ext cx="{emu(box.w)}" cy="{emu(box.h)}"/></a:xfrm>'
    )


def _placeholder(
    idx: int, name: str, box: Box, *, color: Color, bold: bool = False
) -> etree._Element:
    return parse_xml(
        f'<p:sp {_NS}><p:nvSpPr><p:cNvPr id="{40 + idx}" name="{name}"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="body" sz="quarter" idx="{idx}"/></p:nvPr></p:nvSpPr>'
        f"<p:spPr>{_geometry(box)}</p:spPr><p:txBody>"
        '<a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"><a:noAutofit/></a:bodyPr>'
        '<a:lstStyle><a:lvl1pPr marL="0" indent="0" algn="l">'
        '<a:lnSpc><a:spcPct val="100000"/></a:lnSpc><a:spcBef><a:spcPts val="0"/></a:spcBef>'
        f'<a:buNone/><a:defRPr sz="{round(theme.SMALL_SIZE * 100)}" b="{int(bold)}"><a:solidFill>'
        f'<a:schemeClr val="{xml_slot(color)}"/></a:solidFill><a:latin typeface="+mn-lt"/>'
        "</a:defRPr></a:lvl1pPr></a:lstStyle>"
        f'<a:p><a:r><a:rPr lang="pt-BR"/><a:t>{name}</a:t></a:r></a:p></p:txBody></p:sp>'
    )


def _page_number() -> etree._Element:
    return parse_xml(
        f'<p:sp {_NS}><p:nvSpPr><p:cNvPr id="90" name="Número da página"/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr userDrawn="1"/></p:nvSpPr>'
        f"<p:spPr>{_geometry(theme.PAGE_NUMBER)}"
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody>'
        '<a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0"><a:noAutofit/></a:bodyPr>'
        '<a:lstStyle/><a:p><a:pPr algn="r"/>'
        '<a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum">'
        f'<a:rPr lang="pt-BR" sz="{round(theme.SMALL_SIZE * 100)}"><a:solidFill>'
        f'<a:schemeClr val="{xml_slot(Color.MUTED)}"/></a:solidFill></a:rPr>'
        "<a:t>\u2039nº\u203a</a:t></a:fld></a:p></p:txBody></p:sp>"
    )
