"""Product photos on the manufacturers' own sites: which address shows which part.

Every address was opened and the picture looked at. The pictures belong to the manufacturers, so they are not part of
this program: the server fetches them on request and stores them for one organization.

``shows`` is empty when the picture is of the part itself (its type is readable on the product or in the caption, or the
manufacturer names the file after it). Otherwise it names the product in the picture, which is another size of the same
series. Parts without a line here have no checked address: either the manufacturer refuses automatic requests, or there is
no such product, or only a picture of a different kind of product was found.
"""

from __future__ import annotations

import re
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlsplit

from backend.version import get_app_version

MAX_BYTES = 2 * 1024 * 1024
TIMEOUT_S = 15


@dataclass(frozen=True)
class MakerPhoto:
    manufacturer: str
    parts: str  # regular expression for the whole part number
    shows: str
    image: str
    page: str


_LS = "https://pfinder.ls-electric.com"
_LS_IMG = "https://ssqfd-abhdhraad3gkgbcg.a03.azurefd.net/prod/category/"
_LS_PAGE = "https://sol.ls-electric.com/ww/en/product/category/"
_ME = "https://www.mitsubishielectric.com/fa/products/"
_OM_IMG = "https://8z1xg04k.tinifycdn.com/images/{}.jpg?resize.method=fit&resize.width=1000&resize.height=1000"
_OM = "https://industrial.omron.eu/en/products/"
_SE_IMG = "https://download.se.com/files?p_Doc_Ref={}&p_File_Type=rendition_1500_jpg"
_SE = "https://www.se.com/us/en/product/"
_FE_IMG = "https://americas.fujielectric.com/wp-content/uploads/"
_FE = "https://americas.fujielectric.com/products/"
_BK_IMG = "https://multimedia.beckhoff.com/media/"
_BK = "https://www.beckhoff.com/en-en/products/"
_RT_IMG = "https://www.rittal.com/imf/x640/"
_RT = "https://www.rittal.com/com-en/products/"
_RT_FAN = "PG20231215KLI101/PG20231215KLI102/PG20240718KLI001/PRO0299"
_RT_COOLER = "PG20231215KLI101/PG20231215KLI103/PRO44840"

MAKER_PHOTOS = tuple(
    MakerPhoto(*row)
    for row in (
        ("LS Electric", r"ABS\d+c 3P \d+A", "Metasol MCCB", f"{_LS}/asset/img/Metasol%20MCCB.png", f"{_LS}/IEC/product/mccb_metasol.do"),
        ("LS Electric", r"MC-\d+[ab] DC24V", "Metasol MC", f"{_LS}/asset/img/MC.png", f"{_LS}/IEC/product/mc.do"),
        ("LS Electric", r"Metasol MT \(.+\)", "Metasol MT", f"{_LS}/asset/img/TOR.jpg", f"{_LS}/IEC/product/tor.do"),
        ("LS Electric", r"LSLV\d{4}G100-\w+", "G100", f"{_LS_IMG}16821354453260", f"{_LS_PAGE}597"),
        ("LS Electric", r"L7NH[AB]\d{3}U", "L7NH", f"{_LS_IMG}16796370677200", f"{_LS_PAGE}583"),
        ("LS Electric", r"XGI-CPUUN", "", f"{_LS_IMG}16347848286670", f"{_LS_PAGE}440"),
        ("LS Electric", r"XGP-ACF2", "", f"{_LS_IMG}16823933814600", f"{_LS_PAGE}441"),
        ("LS Electric", r"XGF-DC4S", "XGF-DV4A", f"{_LS_IMG}16795581182560", f"{_LS_PAGE}448"),
        ("Mitsubishi Electric", r"NF(63|125|250)-SV 3P \d+A", "NF125-CV", f"{_ME}lvd/lvcb/items/mccb/img/mccb.jpg", f"{_ME}lvd/lvcb/items/mccb/index.html"),
        ("Mitsubishi Electric", r"S-T10 DC24V", "S-T10, AC 200-240 V", f"{_ME}lvd/lvsw/items/lvmc/img/s_t10.png", f"{_ME}lvd/lvsw/items/lvmc/index.html"),
        ("Mitsubishi Electric", r"S-T\d+ DC24V", "S-T32, AC 200-240 V", f"{_ME}lvd/lvsw/items/lvmc/img/s_t32.png", f"{_ME}lvd/lvsw/items/lvmc/index.html"),
        ("Mitsubishi Electric", r"TH-T \(.+\)", "TH-T25KP", f"{_ME}lvd/lvsw/items/thr/img/th-t25kp.png", f"{_ME}lvd/lvsw/items/thr/index.html"),
        ("Mitsubishi Electric", r"FR-E840-\w+-1", "FR-E800", f"{_ME}drv/inv/img/thumbnail_e800.jpg", f"{_ME}drv/inv/items/fr_e/index.html"),
        ("Mitsubishi Electric", r"MR-J5-\d+G", "MR-J5", f"{_ME}drv/servo/items/assets/img/mr_j5_lineup_1.png", f"{_ME}drv/servo/items/mr_j5/index.html"),
        ("Mitsubishi Electric", r"R04CPU", "R120CPU", f"{_ME}cnt/plcr/pmerit/cpu/img/pho_cpu01.jpg", f"{_ME}cnt/plcr/pmerit/cpu/index.html"),
        ("Mitsubishi Electric", r"R61P", "", f"{_ME}cnt/plcr/items/img/thumbnail-power_supply.jpg", f"{_ME}cnt/plcr/items/index.html"),
        ("Mitsubishi Electric", r"R60AD4", "", f"{_ME}cnt/plcr/pmerit/analog/img/pho_analog01.jpg", f"{_ME}cnt/plcr/pmerit/analog/index.html"),
        ("Mitsubishi Electric", r"R60DA4", "R60DAI8", f"{_ME}cnt/plcr/pmerit/analog/img/pho_analog03.jpg", f"{_ME}cnt/plcr/pmerit/analog/index.html"),
        ("Mitsubishi Electric", r"RX41C4", "", f"{_ME}cnt/plcr/pmerit/io/img/pho_io01.jpg", f"{_ME}cnt/plcr/pmerit/io/index.html"),
        ("Mitsubishi Electric", r"RY41NT2P", "RY42NT2P", f"{_ME}cnt/plcr/pmerit/io/img/pho_io09.jpg", f"{_ME}cnt/plcr/pmerit/io/index.html"),
        ("Omron", r"S8VK-G24024", "", _OM_IMG.format("S8VK-G24024"), f"{_OM}S8VK-G24024"),
        ("Omron", r"S8VK-G12024", "", _OM_IMG.format("S8VK-G12024"), f"{_OM}S8VK-G12024"),
        ("Omron", r"G2R-1-SN DC24V", "", _OM_IMG.format("G2R-1-SN-xDC"), f"{_OM}G2R-1-SN-24VDC-S"),
        ("Omron", r"NX-ID5442", "", _OM_IMG.format("NX-ID5442"), f"{_OM}NX-ID5442"),
        ("Omron", r"NX-OD5256", "", _OM_IMG.format("NX-OD5256"), f"{_OM}NX-OD5256"),
        ("Omron", r"NX-AD4608", "", _OM_IMG.format("NX-AD4608"), f"{_OM}NX-AD4608"),
        ("Omron", r"NX102-1000", "NX102-1200", _OM_IMG.format("NX102-1200"), f"{_OM}NX102-1000"),
        ("Omron", r"R88D-1SN\d+H-ECT", "R88D-1SN04H-ECT", _OM_IMG.format("R88D-1SN04H-ECT"), f"{_OM}R88D-1SN04H-ECT"),
        ("Omron", r"G9SE-201 DC24V", "G9SE", _OM_IMG.format("g9se_product_prod"), f"{_OM}g9se"),
        # Omron lists these series up to 12 A, 13 A and 15 kW; larger ones in the catalogue get no picture
        ("Omron", r"J7KC-(09|12)-\d+ DC24V", "J7KC", _OM_IMG.format("j7kc_en_prod"), f"{_OM}j7kc"),
        ("Omron", r"J7TC \(설정 ((\d|1[0-2])(\.\d+)?|13(\.0)?)A\)", "J7TC", _OM_IMG.format("j7tc_en_prod"), f"{_OM}j7tc"),
        ("Omron", r"3G3MX2-A40(0\d\d|1[0-4]\d|150)-E", "MX2", _OM_IMG.format("3g3mx2"), f"{_OM}mx2"),
        *(
            ("Schneider Electric", part, "", _SE_IMG.format(f"{part}_Image"), f"{_SE}{part}/")
            for part in ("LC1D09BD", "LC1D18BD", "LC1D32BD", "LC1D50ABD", "LC1D80BD", "LC1D150BD")
        ),
        ("Schneider Electric", r"XPSUS12AP", "", _SE_IMG.format("XPSUS12AP_main"), f"{_SE}XPSUS12AP/"),
        ("Schneider Electric", r"LV4296\d\d", "ComPact NSX100F", _SE_IMG.format("ODAPB103191-bis"), f"{_SE}LV429630/"),
        ("Schneider Electric", r"C250F3TM\d+", "ComPacT NSX250", _SE_IMG.format("C25W3TM250-image"), f"{_SE}C25F3TM250/"),
        ("Schneider Electric", r"C400F3TM\d+", "ComPacT NSX400", _SE_IMG.format("C40F3TM400_Image"), f"{_SE}C40F3TM400/"),
        ("Schneider Electric", r"TeSys LRD \(설정 (([12]?\d|3[0-7])(\.\d+)?|38(\.0)?)A\)", "LRD16", _SE_IMG.format("LRD16_IoP-Default"), f"{_SE}LRD16/"),
        ("Schneider Electric", r"TeSys LRD \(설정 (\d\d|10[0-3])(\.\d+)?A\)", "LRD3322", _SE_IMG.format("LRD3322_Image"), f"{_SE}LRD3322/"),
        ("Schneider Electric", r"ATV320U00([0-3]\d|40)N4C", "ATV320U04N4C", _SE_IMG.format("ATV320U04N4C_front"), f"{_SE}ATV320U15N4C/"),
        ("Schneider Electric", r"ATV320U0(055|075|110|150)N4C", "ATV320U75N4C", _SE_IMG.format("ATV320_63440_CPF16012"), f"{_SE}ATV320U75N4C/"),
        ("Schneider Electric", r"LXM32MD\d+", "LXM32M", _SE_IMG.format("PF080999"), f"{_SE}LXM32MD18N4/"),
        ("Fuji Electric", r"BW\d+EAG-3P\d+", "BW125RAGU", f"{_FE_IMG}2021/01/KKD07-355-MCCB.png", f"{_FE}power-distribution-control/molded-case-circuit-breakers-mccb/"),
        ("Fuji Electric", r"SC-E\w+/G DC24V", "SC-E3", f"{_FE_IMG}2021/01/KKD13-168-scaled-1.jpg", f"{_FE}power-distribution-control/contactors-thermal-overload-relays/"),
        ("Fuji Electric", r"FRN\d+E2S-\w+", "FRENIC-Ace", f"{_FE_IMG}2017/01/frenic-ace.jpg", f"{_FE}vfd-inverters-ac-drives/frenic-ace/"),
        ("Beckhoff", r"CX5240-0175", "CX5240", f"{_BK_IMG}cx5240__web_preview.png", f"{_BK}ipc/embedded-pcs/cx5200-intel-atom-r-x/cx5240.html"),
        ("Beckhoff", r"CX2100-0004", "", f"{_BK_IMG}cx2100-0004__web_preview.png", f"{_BK}ipc/embedded-pcs/cx20x3-amd-ryzen/cx2100-0004.html"),
        ("Beckhoff", r"EL1809", "", f"{_BK_IMG}el1809__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed1xxx-digital-input/el1809.html"),
        ("Beckhoff", r"EL2809", "", f"{_BK_IMG}el2809__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed2xxx-digital-output/el2809.html"),
        ("Beckhoff", r"EL3054", "", f"{_BK_IMG}el3054_es3054__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed3xxx-analog-input/el3054.html"),
        ("Beckhoff", r"EL4004", "", f"{_BK_IMG}el4004_es4004__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed4xxx-analog-output/el4004.html"),
        ("Rittal", r"Rittal VX 8\d{3}\.\d{3}", "VX25", f"{_RT_IMG}2_56179/", f"{_RT}PG20231215SCH101/PG20240111SCH301/PRO70035?variantId=8606000"),
        ("Rittal", r"Rittal AX 1\d{3}\.\d{3}", "AX", f"{_RT_IMG}78_2068/", f"{_RT}PG20231215SCH101/PG20231512SCH301/PRO70743?variantId=1280000"),
        # Rittal shows a different picture for each of these order numbers
        *(
            ("Rittal", rf"SK {number[:4]}\.{number[4:]}", "", f"{_RT_IMG}{image}/", f"{_RT}{group}?variantId={number}")
            for number, image, group in (
                ("3240100", "78_73", _RT_FAN), ("3243100", "78_78", _RT_FAN),
                ("3185830", "2_53563", _RT_COOLER), ("3186930", "2_53562", _RT_COOLER), ("3188940", "2_53565", _RT_COOLER),
            )
        ),
        ("Rittal", r"SK 3237\.200", "Outlet filter", f"{_RT_IMG}2_35145/", f"{_RT}PG20231215KLI101/PG20231215KLI1008/PG20240123KLI201/PRO0301?variantId=3237200"),
    )
)
_HOSTS = {urlsplit(p.image).hostname for p in MAKER_PHOTOS}


class PhotoUnavailable(Exception):
    """The manufacturer's site did not deliver a usable picture."""


def _check_address(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in _HOSTS or parts.port not in (None, 443):
        raise PhotoUnavailable(f"address is not one of the manufacturers' hosts: {parts.hostname}")


class _StayOnKnownHosts(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str) -> bytes:
    _check_address(url)
    request = urllib.request.Request(url, headers={"User-Agent": f"PanelCraft-AI/{get_app_version()}"})
    try:
        with urllib.request.build_opener(_StayOnKnownHosts).open(request, timeout=TIMEOUT_S) as response:
            data = response.read(MAX_BYTES + 1)
    except OSError as exc:  # no network, refused, timed out, HTTP error
        raise PhotoUnavailable(str(exc)) from exc
    if len(data) > MAX_BYTES:
        raise PhotoUnavailable("picture is too large")
    return data


def find(manufacturer: str, part_number: str) -> MakerPhoto | None:
    maker, part = (" ".join(text.split()) for text in (manufacturer, part_number))
    return next(
        (p for p in MAKER_PHOTOS if p.manufacturer.casefold() == maker.casefold() and re.fullmatch(p.parts, part, re.IGNORECASE)), None
    )


def fetch_all(photos: Iterable[MakerPhoto], fetch: Callable[[str], bytes] = download) -> dict[str, bytes]:
    """Image address -> picture. Each address is fetched once, and addresses that fail are left out."""

    def attempt(url: str) -> bytes | None:
        try:
            return fetch(url)
        except PhotoUnavailable:
            return None

    urls = list(dict.fromkeys(p.image for p in photos))
    with ThreadPoolExecutor(max_workers=4) as pool:
        return {url: data for url, data in zip(urls, pool.map(attempt, urls)) if data is not None}
