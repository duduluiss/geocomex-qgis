# -*- coding: utf-8 -*-
"""
Cliente de dados brutos do Comex Stat (MDIC) para o GeoComex.

Fonte oficial: https://www.gov.br/mdic/pt-br/assuntos/comercio-exterior/estatisticas/base-de-dados-bruta
Arquivos municipais (domicílio fiscal da empresa):
    https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun/EXP_{ANO}_MUN.csv
    https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun/IMP_{ANO}_MUN.csv
Colunas: CO_ANO;CO_MES;SH4;CO_PAIS;SG_UF_MUN;CO_MUN;KG_LIQUIDO;VL_FOB

Características:
  - Downloads via QgsBlockingNetworkRequest (respeita proxy e certificados configurados no QGIS).
  - Cache permanente em disco (~/.geocomex/cache_mdic). O ano corrente é renovado a cada 7 dias,
    pois o MDIC publica os meses novos ao longo do ano.
  - Leitura em streaming (linha a linha) e agregação por município sem carregar o CSV inteiro.
  - Correção automática do prefixo de UF de alguns códigos municipais do MDIC (ex.: SP "34xxxxx").
"""

import csv
import logging
import os
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from .municipality_mapper import MunicipalityMapper

LOGGER = logging.getLogger("GeoComex")

BASE_URL = "https://balanca.mdic.gov.br/balanca/bd"
FIRST_YEAR = 1997
CURRENT_YEAR_MAX_AGE_S = 7 * 24 * 3600
FILE_ENCODING = "latin-1"

ProgressFn = Callable[[int, str], None]


def _noop(_pct: int, _msg: str) -> None:
    return None


def get_cache_dir() -> str:
    candidates = [
        os.path.join(os.path.expanduser("~"), ".geocomex", "cache_mdic"),
        os.path.join(tempfile.gettempdir(), "geocomex_mdic_cache"),
    ]
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            continue
    return tempfile.gettempdir()


def _split_row(line: str) -> List[str]:
    return line.rstrip("\r\n").replace('"', "").split(";")


@dataclass
class ComexQuery:
    years: List[int]
    flows: Tuple[str, ...] = ("EXP", "IMP")
    ufs: Optional[Set[str]] = None              # None = Brasil inteiro
    sh_prefixes: Optional[List[str]] = None     # Ex.: ["1201"] (soja), ["02"] (carnes), None = todos
    fat_agreg: Optional[str] = None             # "01": Básicos, "02": Semimanuf., "03": Manuf., "04": Especiais
    countries: Optional[Set[str]] = None        # Códigos CO_PAIS (3 dígitos). None = todos
    month_start: int = 1
    month_end: int = 12


@dataclass
class ComexResult:
    query: ComexQuery
    records: List[Dict] = field(default_factory=list)
    field_specs: List[Tuple[str, str]] = field(default_factory=list)
    detected_ufs: List[str] = field(default_factory=list)
    yearly_totals: Dict[int, Dict[str, float]] = field(default_factory=dict)
    yearly_kg: Dict[int, Dict[str, float]] = field(default_factory=dict)
    total_prod_exp: Dict[str, float] = field(default_factory=dict)
    total_prod_imp: Dict[str, float] = field(default_factory=dict)
    total_dest_exp: Dict[str, float] = field(default_factory=dict)
    total_orig_imp: Dict[str, float] = field(default_factory=dict)
    total_fat_exp: Dict[str, float] = field(default_factory=dict)
    total_fat_imp: Dict[str, float] = field(default_factory=dict)
    yearly_by_mun: Dict[int, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    unmatched_fob: Dict[str, float] = field(default_factory=dict)
    rows_read: int = 0
    filter_label: str = ""


class ComexStatClient:
    """Download com cache e agregação municipal dos dados brutos do Comex Stat."""

    def __init__(self, cache_dir: Optional[str] = None):
        self.cache_dir = cache_dir or get_cache_dir()
        self.mapper = MunicipalityMapper.instance()
        self._uf_prefix = self._build_uf_prefix_table()
        self._code_fix_cache: Dict[str, str] = {}
        self._countries: Optional[Dict[str, str]] = None
        self._products: Optional[Dict[str, Dict[str, str]]] = None
        self._sh4_to_fat: Optional[Dict[str, str]] = None

    # ------------------------------------------------------------------ download
    def _download(self, rel_path: str, report: ProgressFn, label: str, max_age_s: Optional[float] = None) -> str:
        local = os.path.join(self.cache_dir, rel_path.replace("/", "_"))
        if os.path.exists(local) and os.path.getsize(local) > 0:
            if max_age_s is None or (time.time() - os.path.getmtime(local)) < max_age_s:
                return local

        from qgis.core import QgsBlockingNetworkRequest
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtNetwork import QNetworkRequest

        url = f"{BASE_URL}/{rel_path}"
        report(0, f"Baixando {label} do MDIC...")
        req = QgsBlockingNetworkRequest()

        def _on_progress(received: int, total: int) -> None:
            if total and total > 0:
                pct = int(received * 100 / total)
                try:
                    report(pct, f"Baixando {label}: {received / 1048576:.1f} de {total / 1048576:.1f} MB")
                except Exception:  # noqa: BLE001 - cancelamento: aborta a requisição de forma segura
                    req.abort()

        req.downloadProgress.connect(_on_progress)
        err = req.get(QNetworkRequest(QUrl(url)), forceRefresh=True)
        no_error = getattr(getattr(QgsBlockingNetworkRequest, "ErrorCode", QgsBlockingNetworkRequest), "NoError", 0)
        if err != no_error:
            report(0, "")  # propaga cancelamento, se houver
            raise RuntimeError(f"Falha ao baixar {url}: {req.errorMessage()}")

        content = bytes(req.reply().content())
        if not content:
            raise RuntimeError(f"O MDIC retornou um arquivo vazio para {url}")
        tmp = f"{local}.part"
        with open(tmp, "wb") as f:
            f.write(content)
        os.replace(tmp, local)
        return local

    def _year_file(self, flow: str, year: int, report: ProgressFn) -> str:
        current_year = time.localtime().tm_year
        max_age = CURRENT_YEAR_MAX_AGE_S if year >= current_year - 1 else None
        return self._download(f"comexstat-bd/mun/{flow}_{year}_MUN.csv", report, f"{flow} {year} (municípios)", max_age)

    # ------------------------------------------------------------------ tabelas auxiliares
    def countries(self, report: ProgressFn = _noop) -> Dict[str, str]:
        """{CO_PAIS: NO_PAIS}"""
        if self._countries is None:
            path = self._download("tabelas/PAIS.csv", report, "tabela de países")
            out: Dict[str, str] = {}
            with open(path, "r", encoding=FILE_ENCODING, newline="") as f:
                reader = csv.reader(f, delimiter=";")
                header = [c.strip() for c in next(reader)]
                i_co, i_no = header.index("CO_PAIS"), header.index("NO_PAIS")
                for p in reader:
                    if len(p) > max(i_co, i_no):
                        out[p[i_co].strip()] = p[i_no].strip()
            self._countries = out
        return self._countries

    def products(self, report: ProgressFn = _noop) -> Dict[str, Dict[str, str]]:
        """{'sh4': {codigo: nome}, 'sh2': {...}, 'sec': {sh2: seção}}"""
        if self._products is None:
            path = self._download("tabelas/NCM_SH.csv", report, "tabela de produtos (SH)")
            sh4: Dict[str, str] = {}
            sh2: Dict[str, str] = {}
            sec: Dict[str, str] = {}
            with open(path, "r", encoding=FILE_ENCODING, newline="") as f:
                reader = csv.reader(f, delimiter=";")
                h = [c.strip() for c in next(reader)]
                i4, n4 = h.index("CO_SH4"), h.index("NO_SH4_POR")
                i2, n2 = h.index("CO_SH2"), h.index("NO_SH2_POR")
                ns = h.index("NO_SEC_POR")
                for p in reader:
                    if len(p) <= max(i4, n4, i2, n2, ns):
                        continue
                    sh4.setdefault(p[i4].strip(), p[n4].strip())
                    sh2.setdefault(p[i2].strip(), p[n2].strip())
                    sec.setdefault(p[i2].strip(), p[ns].strip())
            self._products = {"sh4": sh4, "sh2": sh2, "sec": sec}
        return self._products

    def product_name(self, code: str) -> str:
        prods = self._products or {"sh4": {}, "sh2": {}}
        if len(code) == 4:
            return prods["sh4"].get(code, code)
        return prods["sh2"].get(code, code)

    def fat_agreg_map(self, report: ProgressFn = _noop) -> Dict[str, str]:
        """Mapeia SH4 -> CO_FAT_AGREG ('01': Básicos, '02': Semimanuf., '03': Manuf., '04': Especial)."""
        if self._sh4_to_fat is None:
            path = self._download("tabelas/NCM.csv", report, "tabela NCM (Fator Agregado)")
            from collections import Counter, defaultdict
            counts: Dict[str, Counter] = defaultdict(Counter)
            with open(path, "r", encoding=FILE_ENCODING, newline="") as f:
                reader = csv.reader(f, delimiter=";")
                h = [c.strip().strip('"') for c in next(reader)]
                i_ncm = h.index("CO_NCM")
                i_fat = h.index("CO_FAT_AGREG")
                for p in reader:
                    if len(p) > max(i_ncm, i_fat):
                        ncm = p[i_ncm].strip().strip('"')
                        fat = p[i_fat].strip().strip('"')
                        if fat:
                            counts[ncm[:4]][fat] += 1
            self._sh4_to_fat = {sh4: c.most_common(1)[0][0] for sh4, c in counts.items()}
        return self._sh4_to_fat

    # ------------------------------------------------------------------ códigos municipais
    def _build_uf_prefix_table(self) -> Dict[str, str]:
        table: Dict[str, str] = {}
        for code, info in self.mapper.by_ibge.items():
            uf = info.get("uf", "")
            if uf and uf not in table and len(code) == 7:
                table[uf] = code[:2]
        return table

    def fix_municipality_code(self, raw_code: str, uf: str) -> str:
        """Converte o CO_MUN do MDIC para o geocódigo IBGE de 7 dígitos (vazio se não resolvido)."""
        key = f"{uf}:{raw_code}"
        cached = self._code_fix_cache.get(key)
        if cached is not None:
            return cached
        code = raw_code.strip().zfill(7)
        result = ""
        if code in self.mapper.by_ibge:
            result = code
        else:
            prefix = self._uf_prefix.get(uf)
            if prefix:
                alt = prefix + code[2:]
                if alt in self.mapper.by_ibge:
                    result = alt
        self._code_fix_cache[key] = result
        return result

    # ------------------------------------------------------------------ agregação
    def aggregate(self, query: ComexQuery, report: ProgressFn = _noop) -> ComexResult:
        res = ComexResult(query=query)
        self.products(report)
        country_names = self.countries(report)

        years = sorted(set(query.years))
        flows = tuple(f for f in ("EXP", "IMP") if f in query.flows)
        sh_prefixes = tuple(query.sh_prefixes) if query.sh_prefixes else None
        countries = set(query.countries) if query.countries else None
        ufs = set(query.ufs) if query.ufs else None
        m0, m1 = int(query.month_start), int(query.month_end)

        fat_map = self.fat_agreg_map(report)
        fat_sh4_set: Optional[Set[str]] = None
        if query.fat_agreg:
            fat_sh4_set = {sh4 for sh4, fat in fat_map.items() if fat == query.fat_agreg}

        # agg[ibge] = {"EXP_FOB":..., "EXP_KG":..., "IMP_FOB":..., "IMP_KG":...}
        agg: Dict[str, Dict[str, float]] = {}
        prod_exp: Dict[str, Dict[str, float]] = {}
        dest_exp: Dict[str, Dict[str, float]] = {}
        orig_imp: Dict[str, Dict[str, float]] = {}

        steps = max(1, len(years) * len(flows))
        step = 0
        for year in years:
            res.yearly_totals.setdefault(year, {"EXP": 0.0, "IMP": 0.0})
            res.yearly_kg.setdefault(year, {"EXP": 0.0, "IMP": 0.0})
            for flow in flows:
                base_pct = int(step * 100 / steps)
                span = max(1, int(100 / steps))

                def _sub(pct: int, msg: str, _b=base_pct, _s=span) -> None:
                    report(min(99, _b + int(pct * _s * 0.6 / 100)), msg)

                path = self._year_file(flow, year, _sub)
                report(min(99, base_pct + int(span * 0.6)), f"Processando {flow} {year}...")

                with open(path, "r", encoding=FILE_ENCODING) as f:
                    h = _split_row(next(f))
                    i_mes, i_sh4, i_pais = h.index("CO_MES"), h.index("SH4"), h.index("CO_PAIS")
                    i_uf, i_mun = h.index("SG_UF_MUN"), h.index("CO_MUN")
                    i_kg, i_fob = h.index("KG_LIQUIDO"), h.index("VL_FOB")
                    for n, line in enumerate(f):
                        if n % 200000 == 0 and n:
                            report(min(99, base_pct + int(span * 0.6)), f"Processando {flow} {year}: {n:,} linhas".replace(",", "."))
                        p = _split_row(line)
                        if len(p) <= i_fob:
                            continue
                        uf = p[i_uf]
                        if ufs is not None and uf not in ufs:
                            continue
                        mes = int(p[i_mes] or 0)
                        if mes < m0 or mes > m1:
                            continue
                        sh4 = p[i_sh4]
                        if sh_prefixes is not None and not sh4.startswith(sh_prefixes):
                            continue
                        if fat_sh4_set is not None and sh4 not in fat_sh4_set:
                            continue
                        pais = p[i_pais]
                        if countries is not None and pais not in countries:
                            continue
                        try:
                            fob = float(p[i_fob] or 0)
                            kg = float(p[i_kg] or 0)
                        except ValueError:
                            continue
                        res.rows_read += 1
                        res.yearly_totals[year][flow] += fob
                        res.yearly_kg[year][flow] += kg

                        fat = fat_map.get(sh4, "04")
                        if flow == "EXP":
                            res.total_fat_exp[fat] = res.total_fat_exp.get(fat, 0.0) + fob
                            res.total_prod_exp[sh4] = res.total_prod_exp.get(sh4, 0.0) + fob
                            res.total_dest_exp[pais] = res.total_dest_exp.get(pais, 0.0) + fob
                        else:
                            res.total_fat_imp[fat] = res.total_fat_imp.get(fat, 0.0) + fob
                            res.total_prod_imp[sh4] = res.total_prod_imp.get(sh4, 0.0) + fob
                            res.total_orig_imp[pais] = res.total_orig_imp.get(pais, 0.0) + fob

                        ibge = self.fix_municipality_code(p[i_mun], uf)
                        if not ibge:
                            res.unmatched_fob[uf] = res.unmatched_fob.get(uf, 0.0) + fob
                            continue
                        a = agg.get(ibge)
                        if a is None:
                            a = agg[ibge] = {"EXP_FOB": 0.0, "EXP_KG": 0.0, "IMP_FOB": 0.0, "IMP_KG": 0.0}
                        a[f"{flow}_FOB"] += fob
                        a[f"{flow}_KG"] += kg

                        ym = res.yearly_by_mun.setdefault(year, {}).setdefault(
                            ibge, {"EXP_FOB": 0.0, "EXP_KG": 0.0, "IMP_FOB": 0.0, "IMP_KG": 0.0}
                        )
                        ym[f"{flow}_FOB"] += fob
                        ym[f"{flow}_KG"] += kg

                        if flow == "EXP":
                            d = prod_exp.setdefault(ibge, {})
                            d[sh4] = d.get(sh4, 0.0) + fob
                            d2 = dest_exp.setdefault(ibge, {})
                            d2[pais] = d2.get(pais, 0.0) + fob
                        else:
                            d3 = orig_imp.setdefault(ibge, {})
                            d3[pais] = d3.get(pais, 0.0) + fob
                step += 1

        res.field_specs = [
            ("CD_MUN_IBGE", "str"), ("SG_UF", "str"), ("NM_MUN", "str"),
            ("EXP_FOB", "float"), ("EXP_KG", "float"),
            ("IMP_FOB", "float"), ("IMP_KG", "float"),
            ("SALDO_FOB", "float"), ("CORRENTE", "float"),
            ("PROD_PRINC", "str"), ("PCT_PROD", "float"),
            ("DEST_PRINC", "str"), ("PCT_DEST", "float"),
            ("ORIG_PRINC", "str"), ("PCT_ORIG", "float"),
            ("N_PRODUTOS", "int"),
        ]

        detected: Set[str] = set()
        for ibge, a in agg.items():
            info = self.mapper.by_ibge.get(ibge, {})
            uf = info.get("uf", "")
            detected.add(uf)
            exp_fob, imp_fob = a["EXP_FOB"], a["IMP_FOB"]
            rec = {
                "CD_MUN_IBGE": ibge, "SG_UF": uf, "NM_MUN": info.get("nome", ""),
                "EXP_FOB": exp_fob,
                "EXP_KG": a["EXP_KG"], "IMP_FOB": imp_fob, "IMP_KG": a["IMP_KG"],
                "SALDO_FOB": exp_fob - imp_fob, "CORRENTE": exp_fob + imp_fob,
                "PROD_PRINC": "", "PCT_PROD": 0.0, "DEST_PRINC": "", "PCT_DEST": 0.0,
                "ORIG_PRINC": "", "PCT_ORIG": 0.0, "N_PRODUTOS": 0,
            }
            pe = prod_exp.get(ibge)
            if pe and exp_fob > 0:
                top = max(pe.items(), key=lambda kv: kv[1])
                rec["PROD_PRINC"] = f"{top[0]} - {self.product_name(top[0])}"
                rec["PCT_PROD"] = round(top[1] * 100.0 / exp_fob, 2)
                rec["N_PRODUTOS"] = sum(1 for v in pe.values() if v > 0)
            de = dest_exp.get(ibge)
            if de and exp_fob > 0:
                top = max(de.items(), key=lambda kv: kv[1])
                rec["DEST_PRINC"] = country_names.get(top[0], top[0])
                rec["PCT_DEST"] = round(top[1] * 100.0 / exp_fob, 2)
            oi = orig_imp.get(ibge)
            if oi and imp_fob > 0:
                top = max(oi.items(), key=lambda kv: kv[1])
                rec["ORIG_PRINC"] = country_names.get(top[0], top[0])
                rec["PCT_ORIG"] = round(top[1] * 100.0 / imp_fob, 2)
            res.records.append(rec)

        res.detected_ufs = sorted(u for u in detected if u) or sorted(ufs or [])
        if sh_prefixes:
            if len(sh_prefixes) <= 3:
                res.filter_label = ", ".join(f"{c} - {self.product_name(c)}" for c in sh_prefixes)
            else:
                res.filter_label = f"Cesta com {len(sh_prefixes)} produtos SH"
        elif query.fat_agreg:
            fat_names = {
                "01": "Produtos Básicos",
                "02": "Produtos Semimanufaturados",
                "03": "Produtos Manufaturados",
                "04": "Operações Especiais",
            }
            res.filter_label = fat_names.get(query.fat_agreg, f"Fator {query.fat_agreg}")
        report(100, f"Agregação concluída: {len(res.records)} municípios com comércio exterior.")
        return res

    @staticmethod
    def available_years() -> List[int]:
        return list(range(time.localtime().tm_year, FIRST_YEAR - 1, -1))

    @staticmethod
    def iter_filter_codes(text: str) -> Iterable[str]:
        for tok in (text or "").replace(";", ",").split(","):
            tok = tok.strip().split(" ")[0]
            if tok.isdigit() and len(tok) in (2, 4):
                yield tok
