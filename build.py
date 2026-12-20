import io
from pathlib import Path
from typing import Any
from fontTools.merge import Merger
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.scaleUpem import scale_upem
from fontTools.otlLib.builder import buildPairPosClassesSubtable
from fontTools.ttLib.tables import otTables

# ==========================================
# 設定エリア
# ==========================================
SRC_DIR = Path("src")
DIST_DIR = Path("dist")
FONT_FAMILY = "Gin"

# Interの相対スケール倍率（源柔ゴシックに対する大きさの微調整。1.0が等倍、1.03〜1.06程度がUIでは見やすい）
INTER_SCALE_FACTOR = 1.04

# (Interファイル名, 源柔ゴシックファイル名, スタイル名)
WEIGHT_PAIRS = [
    ("Inter_18pt-Medium.ttf", "GenJyuuGothicL-Regular.ttf", "Regular"),
    ("Inter_18pt-SemiBold.ttf", "GenJyuuGothicL-Medium.ttf", "Medium"),
    ("Inter_18pt-Bold.ttf", "GenJyuuGothicL-Bold.ttf", "Bold"),
    # 斜体を追加する場合は以下のように記述（源柔ゴシックは正立のままでOK）
    ("Inter_18pt-MediumItalic.ttf", "GenJyuuGothicL-Regular.ttf", "Italic"),
    ("Inter_18pt-BoldItalic.ttf", "GenJyuuGothicL-Bold.ttf", "Bold Italic"),
]

WEIGHT_CLASS_MAP = {
    "Regular": 400,
    "Italic": 400,
    "Medium": 500,
    "Medium Italic": 500,
    "Bold": 700,
    "Bold Italic": 700,
}

# 源柔ゴシック側を優先したい文字コード（Interのcmapから除外する）
# 日本語文中でInterの幅狭グリフが使われると違和感が出やすい記号類
PREFER_JP_CODEPOINTS = {
    # 既存の記号類
    0x00A7,  # § セクション
    0x00B0,  # ° 度
    0x00B1,  # ± プラスマイナス
    0x00B6,  # ¶ 段落記号
    0x00D7,  # × 乗算
    0x00F7,  # ÷ 除算
    0x2014,  # — EMダッシュ
    0x2015,  # ― ホリゾンタルバー
    0x2018,  # ‘ 左シングルクォート
    0x2019,  # ’ 右シングルクォート
    0x201C,  # “ 左ダブルクォート
    0x201D,  # ” 右ダブルクォート
    0x2025,  # ‥ 二点リーダー
    0x2026,  # … 三点リーダー
    0x203B,  # ※ 米印
    0x2212,  # − マイナス
    0x25A0, 0x25A1,  # ■ □
    0x25B2, 0x25B3,  # ▲ △
    0x25BC, 0x25BD,  # ▼ ▽
    0x25C6, 0x25C7,  # ◆ ◇
    0x25CB, 0x25CF,  # ○ ●
    0x25CE,          # ◎
    0x2605, 0x2606,  # ★ ☆
    0x30FB,          # ・ 中黒
    0xFF65,          # ･ 半角中黒

    # 【追加】UIで頻出する矢印・記号類（Interの細身な矢印より和文と馴染む幅を優先）
    0x2190, 0x2191, 0x2192, 0x2193,  # ← ↑ → ↓
    0x2196, 0x2197, 0x2198, 0x2199,  # ↖ ↗ ↘ ↙
    0x21D2, 0x21D4,                  # ⇒ ⇔
    0x221E,  # ∞ 無限大
    0x223C,  # ∼ チルダ演算子
    0x301C,  # 〜 波ダッシュ
    0xFF5E,  # ～ 全角チルダ
}

SKIP_SYNC_TAGS = {
    "GlyphOrder", "glyf", "loca", "hmtx", "vmtx", "cmap", "name", "GSUB", "GPOS"
}
# ==========================================


def filter_cmap(font: TTFont, exclude_codepoints: set[int]) -> None:
    """指定した文字コードをフォントのcmapテーブルから削除する"""
    if "cmap" not in font:
        return
    for table in font["cmap"].tables:
        if table.isUnicode():
            for cp in exclude_codepoints:
                table.cmap.pop(cp, None)


def sync_table_attributes(font_a: TTFont, font_b: TTFont) -> None:
    """共通テーブルの不足属性を相互に補完し、MergerのNotImplementedErrorを防ぐ"""
    common_tags = (set(font_a.keys()) & set(font_b.keys())) - SKIP_SYNC_TAGS
    for tag in common_tags:
        table_a, table_b = font_a[tag], font_b[tag]
        _copy_missing_attrs(table_a, table_b)
        _copy_missing_attrs(table_b, table_a)


def _copy_missing_attrs(source: Any, target: Any) -> None:
    for attr in dir(source):
        if not attr.startswith("_") and not hasattr(target, attr):
            val = getattr(source, attr)
            if isinstance(val, (int, float, str, bytes)):
                setattr(target, attr, val)


def apply_metrics_and_style(
    font: TTFont,
    base_font: TTFont,
    sub_family: str,
    italic_angle: float,
) -> None:
    """メトリクス・ウェイト・斜体フラグを結合後のフォントに適用する"""
    is_bold = "Bold" in sub_family
    is_italic = "Italic" in sub_family

    # hhea テーブル
    font["hhea"].ascent = base_font["hhea"].ascent
    font["hhea"].descent = base_font["hhea"].descent
    font["hhea"].lineGap = base_font["hhea"].lineGap

    # head.macStyle フラグ
    mac_style = 0
    if is_bold:
        mac_style |= 1 << 0
    if is_italic:
        mac_style |= 1 << 1
    font["head"].macStyle = mac_style

    # post テーブルの傾き角度と下線位置を基準フォントに合わせる
    if "post" in font and "post" in base_font:
        font["post"].italicAngle = italic_angle if is_italic else 0.0
        font["post"].underlinePosition = base_font["post"].underlinePosition
        font["post"].underlineThickness = base_font["post"].underlineThickness

    # OS/2 テーブル
    os2 = font["OS/2"]
    base_os2 = base_font["OS/2"]

    os2.sTypoAscender = base_os2.sTypoAscender
    os2.sTypoDescender = base_os2.sTypoDescender
    os2.sTypoLineGap = base_os2.sTypoLineGap
    os2.usWinAscent = base_os2.usWinAscent
    os2.usWinDescent = base_os2.usWinDescent
    os2.ulCodePageRange1 = base_os2.ulCodePageRange1
    os2.ulCodePageRange2 = base_os2.ulCodePageRange2

    # 打ち消し線・下付き/上付き文字の位置も基準フォントに合わせる
    os2.yStrikeoutPosition = base_os2.yStrikeoutPosition
    os2.yStrikeoutSize = base_os2.yStrikeoutSize
    os2.ySubscriptXSize = base_os2.ySubscriptXSize
    os2.ySubscriptYSize = base_os2.ySubscriptYSize
    os2.ySubscriptXOffset = base_os2.ySubscriptXOffset
    os2.ySubscriptYOffset = base_os2.ySubscriptYOffset
    os2.ySuperscriptXSize = base_os2.ySuperscriptXSize
    os2.ySuperscriptYSize = base_os2.ySuperscriptYSize
    os2.ySuperscriptXOffset = base_os2.ySuperscriptXOffset
    os2.ySuperscriptYOffset = base_os2.ySuperscriptYOffset

    os2.usWeightClass = WEIGHT_CLASS_MAP.get(sub_family, 400)

    # OS/2.fsSelection フラグの再構築
    fs_sel = os2.fsSelection
    fs_sel &= ~((1 << 0) | (1 << 5) | (1 << 6))
    if is_italic:
        fs_sel |= 1 << 0
    if is_bold:
        fs_sel |= 1 << 5
    if not is_bold and not is_italic:
        fs_sel |= 1 << 6
    fs_sel |= 1 << 7  # USE_TYPO_METRICS
    os2.fsSelection = fs_sel

    # 文字幅・Unicode範囲の再計算
    os2.recalcAvgCharWidth(font)
    os2.recalcUnicodeRanges(font)

def apply_tabular_figures_default(font: TTFont) -> None:
    """InterのGSUBテーブルから 'tnum' (等幅数字) の置換ルールを取得し、デフォルトcmapに適用する"""
    if "GSUB" not in font or "cmap" not in font:
        return

    gsub = font["GSUB"].table
    if not gsub.FeatureList or not gsub.LookupList:
        return

    # 'tnum' フィーチャーが参照するLookupインデックスを収集
    tnum_lookup_indices = set()
    for feature_record in gsub.FeatureList.FeatureRecord:
        if feature_record.FeatureTag == "tnum":
            tnum_lookup_indices.update(feature_record.Feature.LookupListIndex)

    # SingleSubst (Type 1) から「通常数字グリフ名 -> 等幅数字グリフ名」のマップを作成
    tnum_map: dict[str, str] = {}
    for idx in tnum_lookup_indices:
        lookup = gsub.LookupList.Lookup[idx]
        for subtable in lookup.SubTable:
            if hasattr(subtable, "mapping"):
                tnum_map.update(subtable.mapping)

    if not tnum_map:
        return

    # cmapテーブルのグリフ名を等幅数字グリフに差し替え
    for table in font["cmap"].tables:
        if table.isUnicode():
            for cp, glyph_name in list(table.cmap.items()):
                if glyph_name in tnum_map:
                    table.cmap[cp] = tnum_map[glyph_name]

def adjust_jp_brackets_metrics(font: TTFont, trim_ratio: float = 0.25) -> None:
    """
    日本語の始め括弧・終わり括弧の外側余白を削り、UIでの間延びを防ぐ
    trim_ratio: 削る余白の割合（0.25 なら全角幅の25%分の外側余白を詰める）
    """
    if "hmtx" not in font or "cmap" not in font:
        return

    best_cmap = font.getBestCmap()
    if not best_cmap:
        return

    hmtx = font["hmtx"]
    upem = font["head"].unitsPerEm
    trim_amount = round(upem * trim_ratio)

    # 始め括弧（左側の余白を削る）
    open_brackets = {
        0x3008, 0x300A, 0x300C, 0x300E, 0x3010, 0x3014, 0x3016, 0x3018, 0x301A, 0xFF08, 0xFF3B, 0xFF5B
    }
    # 終わり括弧・句読点（右側の余白を削る）
    close_brackets = {
        0x3001, 0x3002,  # 、 。
        0x3009, 0x300B, 0x300D, 0x300F, 0x3011, 0x3015, 0x3017, 0x3019, 0x301B, 0xFF09, 0xFF3D, 0xFF5D
    }

    for cp in open_brackets:
        gname = best_cmap.get(cp)
        if gname and gname in hmtx.metrics:
            width, lsb = hmtx.metrics[gname]
            # 左サイドベアリングが十分にある場合のみ左余白と送り幅を詰める
            actual_trim = min(trim_amount, max(0, lsb - 40))
            if actual_trim > 0:
                hmtx.metrics[gname] = (width - actual_trim, lsb - actual_trim)

    for cp in close_brackets:
        gname = best_cmap.get(cp)
        if gname and gname in hmtx.metrics:
            width, lsb = hmtx.metrics[gname]
            # 送り幅（右側の余白）のみを詰める
            hmtx.metrics[gname] = (max(lsb + 40, width - trim_amount), lsb)

def prevent_consecutive_punct_collision(
    font: TTFont, trim_ratio: float = 0.22, recovery_ratio: float = 0.85
) -> None:
    """
    hmtxで一律に詰めた約物が連続した際（例: 、「 や 。」 や 』『 ）の衝突を防ぐため、
    GPOSテーブルの 'kern' フィーチャーにプラスのカーニング（間隔の押し戻し）を追加する。
    """
    if "cmap" not in font or "head" not in font:
        return

    best_cmap = font.getBestCmap()
    if not best_cmap:
        return

    upem = font["head"].unitsPerEm
    # 削った余白の約85%を押し戻す（完全に100%戻すより少し詰まり気味の方がUIでは綺麗に見える）
    push_back = round(upem * trim_ratio * recovery_ratio)
    if push_back <= 0:
        return

    # 1文字目になり得る約物（終わり括弧・句読点）
    first_puncts = {
        0x3001, 0x3002,  # 、 。
        0x3009, 0x300B, 0x300D, 0x300F, 0x3011, 0x3015, 0x3017, 0x3019, 0x301B,
        0xFF09, 0xFF3D, 0xFF5D,
    }
    # 2文字目になり得る約物（始め括弧）
    second_puncts = {
        0x3008, 0x300A, 0x300C, 0x300E, 0x3010, 0x3014, 0x3016, 0x3018, 0x301A,
        0xFF08, 0xFF3B, 0xFF5B,
    }

    first_glyphs = [best_cmap[cp] for cp in first_puncts if cp in best_cmap]
    second_glyphs = [best_cmap[cp] for cp in second_puncts if cp in best_cmap]

    if not first_glyphs or not second_glyphs:
        return

    # クラスベースのペアカーニング（PairPos Format 2）を構築
    # ValueRecord: XAdvance に push_back を加算して次の文字との距離を広げる
    value_record = otTables.ValueRecord()
    value_record.XAdvance = push_back

    pairs = {
        (tuple(sorted(set(first_glyphs))), tuple(sorted(set(second_glyphs)))): (
            value_record,
            None,
        )
    }
    subtable = buildPairPosClassesSubtable(pairs, font.getReverseGlyphMap())

    # GPOSテーブルが存在しない場合は初期化
    if "GPOS" not in font:
        gpos_table = otTables.GPOS()
        gpos_table.Version = 0x00010000
        gpos_table.ScriptList = otTables.ScriptList()
        gpos_table.ScriptList.ScriptRecord = []
        gpos_table.FeatureList = otTables.FeatureList()
        gpos_table.FeatureList.FeatureRecord = []
        gpos_table.LookupList = otTables.LookupList()
        gpos_table.LookupList.Lookup = []
        font["GPOS"] = newTable("GPOS")
        font["GPOS"].table = gpos_table

    gpos = font["GPOS"].table

    # 新しい PairPos Lookup を追加
    lookup = otTables.Lookup()
    lookup.LookupType = 2  # Pair Adjustment
    lookup.LookupFlag = 0
    lookup.SubTable = [subtable]
    lookup.SubTableCount = 1

    new_lookup_idx = len(gpos.LookupList.Lookup)
    gpos.LookupList.Lookup.append(lookup)
    gpos.LookupList.LookupCount = len(gpos.LookupList.Lookup)

    # 既存の 'kern' フィーチャーすべてにこのLookupを紐付ける（なければ新規作成）
    kern_found = False
    for feat_rec in gpos.FeatureList.FeatureRecord:
        if feat_rec.FeatureTag == "kern":
            feat_rec.Feature.LookupListIndex.append(new_lookup_idx)
            feat_rec.Feature.LookupCount = len(feat_rec.Feature.LookupListIndex)
            kern_found = True

    if not kern_found:
        feat = otTables.Feature()
        feat.FeatureParams = None
        feat.LookupListIndex = [new_lookup_idx]
        feat.LookupCount = 1

        feat_rec = otTables.FeatureRecord()
        feat_rec.FeatureTag = "kern"
        feat_rec.Feature = feat

        gpos.FeatureList.FeatureRecord.append(feat_rec)
        gpos.FeatureList.FeatureCount = len(gpos.FeatureList.FeatureRecord)
        new_feat_idx = gpos.FeatureList.FeatureCount - 1

        # ScriptList (DFLT, latn, kana, hani 等) にも 'kern' フィーチャーを登録
        for script_rec in gpos.ScriptList.ScriptRecord:
            lang_sys = script_rec.Script.DefaultLangSys
            if lang_sys is not None:
                lang_sys.FeatureIndex.append(new_feat_idx)
                lang_sys.FeatureCount = len(lang_sys.FeatureIndex)

def update_name_table(font: TTFont, family: str, sub_family: str) -> None:
    """フォント名（nameテーブル）を書き換える"""
    is_italic = "Italic" in sub_family

    if sub_family in ("Regular", "Bold", "Italic", "Bold Italic"):
        win_family = family
        win_sub = sub_family
    else:
        base_weight = sub_family.replace(" Italic", "")
        win_family = f"{family} {base_weight}"
        win_sub = "Italic" if is_italic else "Regular"

    full_name = f"{family} {sub_family}" if sub_family != "Regular" else family
    ps_name = f"{family}-{sub_family.replace(' ', '')}"
    unique_id = f"1.000;{ps_name}"

    name_records = {
        1: win_family,
        2: win_sub,
        3: unique_id,
        4: full_name,
        6: ps_name,
        16: family,      # Typographic Family name
        17: sub_family,  # Typographic Subfamily name
    }

    name_table = font["name"]
    name_table.names = []
    for name_id, text in name_records.items():
        name_table.setName(text, name_id, 3, 1, 0x409)   # Windows (English)
        name_table.setName(text, name_id, 3, 1, 0x0411)  # Windows (Japanese)
        name_table.setName(text, name_id, 1, 0, 0)       # Mac (Roman)
        name_table.setName(text, name_id, 1, 1, 11)      # Mac (Japanese)


def to_bytes_io(font: TTFont) -> io.BytesIO:
    """TTFontオブジェクトをメモリ上のストリームに書き出す"""
    buf = io.BytesIO()
    font.save(buf)
    buf.seek(0)
    return buf


def build_font(inter_file: str, genjyuu_file: str, sub_family: str) -> None:
    inter_path = SRC_DIR / inter_file
    genjyuu_path = SRC_DIR / genjyuu_file
    safe_style = sub_family.replace(" ", "")
    output_path = DIST_DIR / f"{FONT_FAMILY}-{safe_style}.ttf"

    if not inter_path.exists() or not genjyuu_path.exists():
        print(f"スキップ（元ファイルが見つかりません）: {inter_file} / {genjyuu_file}")
        return

    font_inter = TTFont(inter_path)
    font_genjyuu = TTFont(genjyuu_path)

    # 1. Interのサイズ微調整＋UPMを源柔ゴシックに統一
    target_upem = font_genjyuu["head"].unitsPerEm
    inter_upem = font_inter["head"].unitsPerEm

    if inter_upem != target_upem or INTER_SCALE_FACTOR != 1.0:
        scaled_upem = round(target_upem * INTER_SCALE_FACTOR)
        scale_upem(font_inter, scaled_upem)
        font_inter["head"].unitsPerEm = target_upem

    # 2. 約物・記号の優先度調整（Interから除外して源柔ゴシック側を使わせる）
    filter_cmap(font_inter, PREFER_JP_CODEPOINTS)

    # 【追加】Interのデフォルト数字を等幅(tnum)に切り替え
    apply_tabular_figures_default(font_inter)

    # Interの斜体角度を退避
    inter_italic_angle = font_inter["post"].italicAngle if "post" in font_inter else 0.0

    # 3. 共通テーブルの属性補完
    sync_table_attributes(font_inter, font_genjyuu)

    # 4. オンメモリでフォントを結合（Interを優先）
    merger = Merger()
    merger.options.drop_tables = ["vhea", "vmtx"]
    merged_font = merger.merge([to_bytes_io(font_inter), to_bytes_io(font_genjyuu)])

    # 【追加】日本語の括弧・句読点の外側余白を詰めてUI向けに最適化
    trim_ratio = 0.22
    adjust_jp_brackets_metrics(merged_font, trim_ratio=trim_ratio)
    # 連続約物（例: 、「 や 。」 や 』『 ）の詰まりすぎをGPOSカーニングで保護
    prevent_consecutive_punct_collision(merged_font, trim_ratio=trim_ratio, recovery_ratio=0.85)

    # 5. メトリクス・ウェイト・斜体・フォント名の設定と保存
    apply_metrics_and_style(merged_font, font_genjyuu, sub_family, inter_italic_angle)
    update_name_table(merged_font, FONT_FAMILY, sub_family)

    merged_font.save(output_path)
    print(f"作成完了: {output_path}")


if __name__ == "__main__":
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for inter_f, genjyuu_f, style in WEIGHT_PAIRS:
        build_font(inter_f, genjyuu_f, style)

