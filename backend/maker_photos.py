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
_RT_ANY = "deep/{}"
_RT_COOLER = "PG20231215KLI101/PG20231215KLI103/PRO44840"

MAKER_PHOTOS = tuple(
    MakerPhoto(*row)
    for row in (
        ("LS Electric", r"ABS\d+c/\d+", "Metasol MCCB", f"{_LS}/asset/img/Metasol%20MCCB.png", f"{_LS}/IEC/product/mccb_metasol.do"),
        ("LS Electric", r"MC-\d+[ab] DC24V", "Metasol MC", f"{_LS}/asset/img/MC.png", f"{_LS}/IEC/product/mc.do"),
        ("LS Electric", r"(Metasol MT|MT-\d+/3K) .+", "Metasol MT", f"{_LS}/asset/img/TOR.jpg", f"{_LS}/IEC/product/tor.do"),
        ("LS Electric", r"LSLV\d{4}G100-\w+", "G100", f"{_LS_IMG}16821354453260", f"{_LS_PAGE}597"),
        ("LS Electric", r"L7NH[AB]\d{3}U", "L7NH", f"{_LS_IMG}16796370677200", f"{_LS_PAGE}583"),
        ("LS Electric", r"XGI-CPUUN", "", f"{_LS_IMG}16347848286670", f"{_LS_PAGE}440"),
        ("LS Electric", r"XGP-ACF2", "", f"{_LS_IMG}16823933814600", f"{_LS_PAGE}441"),
        ("LS Electric", r"XGF-DV4S", "XGF-DV4A", f"{_LS_IMG}16795581182560", f"{_LS_PAGE}448"),
        ("Mitsubishi Electric", r"NF(125|250)-SV 3P \d+A", "NF125-CV", f"{_ME}lvd/lvcb/items/mccb/img/mccb.jpg", f"{_ME}lvd/lvcb/items/mccb/index.html"),
        ("Mitsubishi Electric", r"SD-T\d+ DC24V", "S-T32 (AC coil)", f"{_ME}lvd/lvsw/items/lvmc/img/s_t32.png", f"{_ME}lvd/lvsw/items/lvmc/index.html"),
        ("Mitsubishi Electric", r"TH-T(\d+KP)? .+", "TH-T25KP", f"{_ME}lvd/lvsw/items/thr/img/th-t25kp.png", f"{_ME}lvd/lvsw/items/thr/index.html"),
        ("Mitsubishi Electric", r"FR-E8[24]0S?-[\d.]+K-1", "FR-E800", f"{_ME}drv/inv/img/thumbnail_e800.jpg", f"{_ME}drv/inv/items/fr_e/index.html"),
        ("Mitsubishi Electric", r"MR-J5-\d+G", "MR-J5", f"{_ME}drv/servo/items/assets/img/mr_j5_lineup_1.png", f"{_ME}drv/servo/items/mr_j5/index.html"),
        ("Mitsubishi Electric", r"R04CPU", "R120CPU", f"{_ME}cnt/plcr/pmerit/cpu/img/pho_cpu01.jpg", f"{_ME}cnt/plcr/pmerit/cpu/index.html"),
        ("Mitsubishi Electric", r"R61P", "", f"{_ME}cnt/plcr/items/img/thumbnail-power_supply.jpg", f"{_ME}cnt/plcr/items/index.html"),
        ("Mitsubishi Electric", r"R60AD4", "", f"{_ME}cnt/plcr/pmerit/analog/img/pho_analog01.jpg", f"{_ME}cnt/plcr/pmerit/analog/index.html"),
        ("Mitsubishi Electric", r"R60DA4", "R60DAI8", f"{_ME}cnt/plcr/pmerit/analog/img/pho_analog03.jpg", f"{_ME}cnt/plcr/pmerit/analog/index.html"),
        ("Mitsubishi Electric", r"RX41C4", "", f"{_ME}cnt/plcr/pmerit/io/img/pho_io01.jpg", f"{_ME}cnt/plcr/pmerit/io/index.html"),
        ("Mitsubishi Electric", r"RY41NT2P", "RY42NT2P", f"{_ME}cnt/plcr/pmerit/io/img/pho_io09.jpg", f"{_ME}cnt/plcr/pmerit/io/index.html"),
        ("Omron", r"S8VK-G24024", "", _OM_IMG.format("S8VK-G24024"), f"{_OM}S8VK-G24024"),
        ("Omron", r"S8VK-G12024", "", _OM_IMG.format("S8VK-G12024"), f"{_OM}S8VK-G12024"),
        ("Omron", r"G2R-1-SN DC24\(S\)", "", _OM_IMG.format("G2R-1-SN-xDC"), f"{_OM}G2R-1-SN-24VDC-S"),
        ("Omron", r"NX-ID5442", "", _OM_IMG.format("NX-ID5442"), f"{_OM}NX-ID5442"),
        ("Omron", r"NX-OD5256", "", _OM_IMG.format("NX-OD5256"), f"{_OM}NX-OD5256"),
        ("Omron", r"NX-AD3208", "", _OM_IMG.format("NX-AD3208"), f"{_OM}NX-AD3208"),
        ("Omron", r"NX102-1000", "NX102-1200", _OM_IMG.format("NX102-1200"), f"{_OM}NX102-1000"),
        ("Omron", r"R88D-1SN\d+H-ECT", "R88D-1SN04H-ECT", _OM_IMG.format("R88D-1SN04H-ECT"), f"{_OM}R88D-1SN04H-ECT"),
        ("Omron", r"G9SE-201 DC24", "G9SE", _OM_IMG.format("g9se_product_prod"), f"{_OM}g9se"),
        ("Omron", r"J7KN-18D-10 24D", "", _OM_IMG.format("J7KN-18D-10"), f"{_OM}J7KN-18D-10-24D"),
        ("Omron", r"J7KN-10D-10 24D", "J7KN-18D-10", _OM_IMG.format("J7KN-18D-10"), f"{_OM}j7kn"),
        ("Omron", r"J7KN-(32|40) 24D", "J7KN-24", _OM_IMG.format("j7kn-24_230_prod"), f"{_OM}j7kn"),
        ("Omron", r"3G3MX2-A[24B]\d{3}-EV2", "MX2", _OM_IMG.format("3g3mx2"), f"{_OM}mx2"),
        *(
            ("Schneider Electric", part, "", _SE_IMG.format(f"{part}_Image"), f"{_SE}{part}/")
            for part in ("LC1D09BD", "LC1D18BD", "LC1D32BD", "LC1D50ABD", "LC1D80BD", "LC1D150BD")
        ),
        ("Schneider Electric", r"XPSUAF13AP", "", _SE_IMG.format("XPSUAF13AP_main"), f"{_SE}XPSUAF13AP/"),
        ("Schneider Electric", r"C1[06]F3TM\d+", "ComPact NSX100F", _SE_IMG.format("ODAPB103191-bis"), f"{_SE}LV429630/"),
        ("Schneider Electric", r"C25F3TM\d+", "ComPacT NSX250", _SE_IMG.format("C25W3TM250-image"), f"{_SE}C25F3TM250/"),
        ("Schneider Electric", r"C40F3TM\d+", "ComPacT NSX400", _SE_IMG.format("C40F3TM400_Image"), f"{_SE}C40F3TM400/"),
        ("Schneider Electric", r"LRD(0[1-8]|1[0246]|2[12]|32|35)", "LRD16", _SE_IMG.format("LRD16_IoP-Default"), f"{_SE}LRD16/"),
        ("Schneider Electric", r"LRD33\d\d", "LRD3322", _SE_IMG.format("LRD3322_Image"), f"{_SE}LRD3322/"),
        ("Schneider Electric", r"ATV320U\d\d(N4|M[23])C", "ATV320U04N4C", _SE_IMG.format("ATV320U04N4C_front"), f"{_SE}ATV320U15N4C/"),
        ("Schneider Electric", r"ATV320U\d\d(N4|M[23])B", "ATV320 N4B", _SE_IMG.format("ATV320U_IoP_N4B_Front"), "https://www.se.com/uk/en/product/ATV320U75N4B/"),
        ("Schneider Electric", r"ATV320D1\dN4B", "ATV320 N4B", _SE_IMG.format("ATV320D_IoP_N4B_front"), "https://www.se.com/uk/en/product/ATV320D15N4B/"),
        ("Schneider Electric", r"LXM32M[UD]\d\dM2", "LXM32M", _SE_IMG.format("PF080999"), f"{_SE}LXM32MD18N4/"),
        ("Fuji Electric", r"BW\d+[JS]AG-3P\d+", "BW125RAGU", f"{_FE_IMG}2021/01/KKD07-355-MCCB.png", f"{_FE}power-distribution-control/molded-case-circuit-breakers-mccb/"),
        ("Fuji Electric", r"SC-E\w+(/G)? DC24V", "SC-E3", f"{_FE_IMG}2021/01/KKD13-168-scaled-1.jpg", f"{_FE}power-distribution-control/contactors-thermal-overload-relays/"),
        ("Fuji Electric", r"FRN\d+E2S-\w+", "FRENIC-Ace", f"{_FE_IMG}2017/01/frenic-ace.jpg", f"{_FE}vfd-inverters-ac-drives/frenic-ace/"),
        ("Beckhoff", r"CX5240-0175", "CX5240", f"{_BK_IMG}cx5240__web_preview.png", f"{_BK}ipc/embedded-pcs/cx5200-intel-atom-r-x/cx5240.html"),
        ("Beckhoff", r"EL1809", "", f"{_BK_IMG}el1809__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed1xxx-digital-input/el1809.html"),
        ("Beckhoff", r"EL2809", "", f"{_BK_IMG}el2809__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed2xxx-digital-output/el2809.html"),
        ("Beckhoff", r"EL3054", "", f"{_BK_IMG}el3054_es3054__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed3xxx-analog-input/el3054.html"),
        ("Beckhoff", r"EL4004", "", f"{_BK_IMG}el4004_es4004__web_preview.png", f"{_BK}i-o/ethercat-terminals/el-ed4xxx-analog-output/el4004.html"),
        ("Rittal", r"VX 8806\.000", "", f"{_RT_IMG}78_815/", f"{_RT}PG20231215SCH101/PG20240111SCH301/PRO70035?variantId=8806000"),
        ("Rittal", r"VX 8\d{3}\.000", "VX25", f"{_RT_IMG}2_56179/", f"{_RT}PG20231215SCH101/PG20240111SCH301/PRO70035?variantId=8606000"),
        ("Rittal", r"AX 1281\.000", "", f"{_RT_IMG}78_2105/", f"{_RT}PG20231215SCH101/PG20231512SCH301/PRO70743?variantId=1281000"),
        ("Rittal", r"AX 1\d{3}\.\d{3}", "AX", f"{_RT_IMG}78_2068/", f"{_RT}PG20231215SCH101/PG20231512SCH301/PRO70743?variantId=1280000"),
        # Rittal shows a different picture for each of these order numbers
        *(
            ("Rittal", rf"SK {number[:4]}\.{number[4:]}", "", f"{_RT_IMG}{image}/", _RT + (group.format(number) if "{}" in group else f"{group}?variantId={number}"))
            for number, image, group in (
                ("3240100", "78_73", _RT_FAN), ("3241100", "2_35120", _RT_FAN), ("3243100", "78_78", _RT_FAN),
                ("3179800", "2_53830", _RT_ANY), ("3184800", "2_53840", _RT_ANY), ("3187930", "2_53562", _RT_COOLER),
                ("3185830", "2_53563", _RT_COOLER), ("3186930", "2_53562", _RT_COOLER), ("3188940", "2_53565", _RT_COOLER),
                ("3241700", "2_54812", _RT_ANY), ("3243700", "2_54814", _RT_ANY), ("3240300", "2_54842", _RT_ANY), ("3243300", "2_54844", _RT_ANY),
                ("3479800", "78_5925", _RT_ANY), ("3484800", "78_5933", _RT_ANY), ("3485830", "78_5932", _RT_ANY), ("3487930", "78_5929", _RT_ANY),
                ("3235610", "78_3563", _RT_ANY), ("3235620", "78_3561", _RT_ANY),
            )
        ),
        *(
            ("Rittal", rf"VX {number[:4]}\.{number[4:]}", "", f"{_RT_IMG}{image}/", _RT + _RT_ANY.format(number))
            for number, image in (("8105245", "78_896"), ("8106245", "78_900"), ("8617500", "2_48441"))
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
    request = urllib.request.Request(url, headers={"User-Agent": f"PanelCraft-AI/{get_app_version()}"})  # noqa: S310 - checked above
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
