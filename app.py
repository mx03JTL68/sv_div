"""Dashboard Streamlit : dividendes et opportunités d'achat.

Source : classeur Google Sheets (onglet « Dividendes »), lu via son identifiant.
L'identifiant est lu dans les secrets Streamlit (SHEET_ID), jamais dans le code.
Le classeur doit être partagé en « Tous les utilisateurs disposant du lien : lecteur ».
"""
import datetime as dt
import io
import re
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Dividendes | Opportunités", page_icon="📈", layout="wide")

# ======================================================================
# CONFIGURATION : à modifier si la structure de la feuille change
# (les lettres correspondent aux colonnes de la feuille Google Sheets)
# ======================================================================
COL_NOM = "A"             # nom de la valeur
COL_DATE_DIV = "B"        # date du dernier dividende (sert à estimer le prochain)
COL_COURS_ACTUEL = "C"    # cours actuel (GOOGLEFINANCE)

# Années : (colonne du cours, colonne du dividende). Le rendement est recalculé
# (dividende / cours), les colonnes « % » de la feuille ne sont donc pas lues.
ANNEES = {2027: ("E", "F"), 2026: ("H", "I"), 2025: ("K", "L"), 2024: ("N", "O")}

# « Flashs » de cours : première et dernière colonne (la dernière = cours du jour)
FLASH_DEBUT, FLASH_FIN = "S", "X"

LIGNE_ENTETE = 2          # ligne contenant les en-têtes / dates des flashs
PREMIERE_LIGNE = 3        # première ligne de données

# Un rendement 25 % au-dessus de sa moyenne historique = note maximale
AMPLITUDE_REND = 0.25

# Palette du dégradé (vert = bon moment pour acheter, rouge clair = cher)
COULEURS = ["#57bb8a", "#8cd29d", "#ffd666", "#f4a261", "#e67c73"]
# ======================================================================

SIG_OPP, SIG_SURV, SIG_ATT, SIG_NA = "🟢 Opportunité", "🟠 À surveiller", "⚪ Attendre", "— Données insuffisantes"


# ---------------------------------------------------------------- utilitaires
def idx(lettre: str) -> int:
    """'A' -> 0, 'S' -> 18, 'AA' -> 26"""
    n = 0
    for ch in lettre.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def to_num(v) -> float:
    """Convertit '1 234,56 €', '3.2', 3.2, '' ... en float (NaN si impossible)."""
    if v is None:
        return np.nan
    if isinstance(v, (int, float, np.number)):
        return float(v)
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if s in ("", "-"):
        return np.nan
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return np.nan


def etiquette(v) -> str:
    if v is None or (not isinstance(v, str) and pd.isna(v)) or str(v).strip() == "":
        return ""
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return v.strftime("%d/%m/%y")
    s = str(v).strip()
    d = pd.to_datetime(s, dayfirst=True, errors="coerce", format="mixed")
    return s if pd.isna(d) else d.strftime("%d/%m/%y")


# ---------------------------------------------------------------- chargement
def secret(cle: str):
    try:
        return st.secrets.get(cle)
    except Exception:  # pas de fichier de secrets
        return None


def url_feuille():
    """URL CSV de la feuille : SHEET_ID (+ SHEET_NAME / SHEET_GID) ou, à défaut, SHEET_CSV_URL."""
    sid = secret("SHEET_ID")
    if sid:
        gid = secret("SHEET_GID")
        if gid:  # export brut : conserve les dates des en-têtes (recommandé)
            return f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv&gid={gid}"
        nom = urllib.parse.quote(str(secret("SHEET_NAME") or "Dividendes"))
        return f"https://docs.google.com/spreadsheets/d/{sid}/gviz/tq?tqx=out:csv&sheet={nom}&headers=0"
    return secret("SHEET_CSV_URL")


@st.cache_data(ttl=600, show_spinner="Lecture de la feuille Google Sheets…")
def charger_url(url: str) -> pd.DataFrame:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        texte = r.read().decode("utf-8-sig")
    if texte.lstrip()[:1] == "<":
        raise ValueError("Google a renvoyé une page web et non les données : vérifiez que le classeur est "
                         "partagé en « Tous les utilisateurs disposant du lien : lecteur », "
                         "et que le nom de l'onglet est correct.")
    return pd.read_csv(io.StringIO(texte), header=None, dtype=str, keep_default_na=False)


def charger_fichier(f) -> pd.DataFrame:
    if f.name.lower().endswith(".csv"):
        return pd.read_csv(f, header=None, dtype=str, keep_default_na=False)
    xl = pd.ExcelFile(f)
    onglet = "Dividendes" if "Dividendes" in xl.sheet_names else xl.sheet_names[0]
    return xl.parse(onglet, header=None)


# ---------------------------------------------------------------- calculs
def construire(raw: pd.DataFrame, poids: tuple, seuil_opp: int):
    n_col = max(raw.shape[1], idx(FLASH_FIN) + 1, idx("P") + 1)
    raw = raw.reindex(columns=range(n_col))

    entetes = raw.iloc[LIGNE_ENTETE - 1]
    data = raw.iloc[PREMIERE_LIGNE - 1:]
    noms = data[idx(COL_NOM)]
    data = data[noms.notna() & noms.astype(str).str.strip().ne("")].copy()

    def num(lettre):
        return data[idx(lettre)].map(to_num)

    # --- cours et flashs
    i_deb, i_fin = idx(FLASH_DEBUT), idx(FLASH_FIN)
    flash = pd.DataFrame({i: data[i].map(to_num) for i in range(i_deb, i_fin + 1)})
    cours = num(COL_COURS_ACTUEL).fillna(flash[i_fin])
    flash[i_fin] = flash[i_fin].fillna(cours)

    labels = [etiquette(entetes[i]) or f"Flash {n}" for n, i in enumerate(range(i_deb, i_fin + 1), 1)]
    labels[-1] = "Aujourd'hui"
    flash.columns = labels

    f_min, f_max, f_moy = flash.min(axis=1), flash.max(axis=1), flash.mean(axis=1)
    ecart_flash = (f_max - f_min).where(f_max > f_min)
    pos = ((cours - f_min) / ecart_flash).clip(0, 1)          # 0 = au plus bas, 1 = au plus haut

    # --- rendements
    rend = pd.DataFrame({an: num(d) / num(c) for an, (c, d) in ANNEES.items()})
    rend = rend.replace([np.inf, -np.inf], np.nan)
    divs = pd.DataFrame({an: num(d) for an, (_, d) in sorted(ANNEES.items(), reverse=True)})
    div_ref = divs.bfill(axis=1).iloc[:, 0]                   # dernier dividende connu
    rend_actuel = div_ref / cours
    rend_hist = rend.mean(axis=1)
    ecart_rend = rend_actuel - rend_hist
    ecart_rel = rend_actuel / rend_hist - 1

    # --- score d'opportunité (0-100), pondération ignorant les composantes manquantes
    s_prix = 100 * (1 - pos)
    s_rel = ((ecart_rel + AMPLITUDE_REND) / (2 * AMPLITUDE_REND)).clip(0, 1) * 100
    s_abs = rend_actuel.rank(pct=True) * 100
    comp = pd.concat([s_prix, s_rel, s_abs], axis=1).values.astype(float)
    w = np.array(poids, dtype=float)
    den = (~np.isnan(comp) * w).sum(axis=1)
    score = np.where(den > 0, np.nansum(comp * w, axis=1) / np.where(den > 0, den, 1), np.nan)

    # --- prochain détachement estimé (date du dernier dividende + n années)
    d0 = pd.to_datetime(data[idx(COL_DATE_DIV)], dayfirst=True, errors="coerce", format="mixed")
    auj = pd.Timestamp(dt.date.today())

    def prochaine(d):
        if pd.isna(d):
            return pd.NaT
        d = d + pd.DateOffset(years=max(0, auj.year - d.year))
        return d + pd.DateOffset(years=1) if d < auj else d

    prochain = d0.map(prochaine)
    jours = (prochain - auj).dt.days

    df = pd.DataFrame({
        "nom": data[idx(COL_NOM)].astype(str).str.strip(),
        "cours": cours, "f_min": f_min, "f_max": f_max, "f_moy": f_moy,
        "vs_min": cours / f_min - 1, "vs_moy": cours / f_moy - 1, "pos": pos,
        "n_flash": flash.notna().sum(axis=1),
        "rend": rend_actuel, "rend_hist": rend_hist, "ecart": ecart_rend,
        "prochain": prochain, "jours": jours, "score": score,
    })
    df["signal"] = np.select(
        [df.score >= seuil_opp, df.score >= seuil_opp - 20, df.score.notna()],
        [SIG_OPP, SIG_SURV, SIG_ATT], SIG_NA)
    df["plus_bas"] = (df.pos <= 0.0001) & (df.n_flash >= 3)

    rend = rend.rename(columns=str)
    rend.insert(0, "Actuel", rend_actuel)
    rend = rend[["Actuel"] + [str(a) for a in sorted(ANNEES, reverse=True)]]
    return df.reset_index(drop=True), flash.reset_index(drop=True), rend.reset_index(drop=True)


# ---------------------------------------------------------------- graphiques
def heatmap(valeurs: pd.DataFrame, noms, inverse: bool, fmt):
    """Dégradé par ligne : chaque ligne est normalisée sur son propre min / max."""
    mn, mx = valeurs.min(axis=1), valeurs.max(axis=1)
    z = valeurs.sub(mn, axis=0).div((mx - mn).where(mx > mn), axis=0)
    z = z.where(mx > mn, 0.5).where(valeurs.notna())
    echelle = COULEURS[::-1] if inverse else COULEURS
    texte = valeurs.map(lambda v: "" if pd.isna(v) else fmt(v))
    fig = go.Figure(go.Heatmap(
        z=z.values, x=list(valeurs.columns), y=list(noms), text=texte.values,
        texttemplate="%{text}", colorscale=[[i / 4, c] for i, c in enumerate(echelle)],
        showscale=False, xgap=2, ygap=2, hoverongaps=False, hoverinfo="skip"))
    fig.update_yaxes(autorange="reversed", dtick=1)
    fig.update_xaxes(side="top")
    fig.update_layout(height=max(300, 22 * len(noms) + 80), margin=dict(l=10, r=10, t=40, b=10))
    return fig


# ---------------------------------------------------------------- barre latérale
with st.sidebar:
    st.header("Réglages")
    if st.button("🔄 Actualiser les données", width="stretch"):
        st.cache_data.clear()
        st.rerun()

    st.subheader("Pondération du score")
    wp = st.slider("Cours bas vs flashs précédents", 0, 100, 40)
    wr = st.slider("Rendement vs sa moyenne historique", 0, 100, 40)
    wa = st.slider("Niveau de rendement absolu", 0, 100, 20)
    seuil_opp = st.slider("Seuil « Opportunité »", 50, 95, 75,
                          help="« À surveiller » = 20 points sous ce seuil")
    jours_max = st.slider("Détachement estimé sous (jours)", 0, 365, 365,
                          help="365 = pas de filtre sur la date")

    with st.expander("Source des données"):
        fichier = st.file_uploader("Remplacer par un export (.xlsx / .csv)", type=["xlsx", "csv"])

if wp + wr + wa == 0:
    st.sidebar.warning("Tous les poids sont à 0 : pondération égale utilisée.")
    wp = wr = wa = 1

# ---------------------------------------------------------------- données
url = url_feuille()

try:
    if fichier is not None:
        raw = charger_fichier(fichier)
    elif url:
        raw = charger_url(url)
    else:
        st.title("📈 Dividendes | Opportunités d'achat")
        st.info("Aucune source configurée. Ajoutez `SHEET_ID` dans les secrets de l'app "
                "(voir le README), ou chargez un export dans la barre latérale.")
        st.stop()
    df, flash, rend = construire(raw, (wp, wr, wa), seuil_opp)
except Exception as e:  # noqa: BLE001
    st.error(f"Impossible de lire les données : {e}")
    st.stop()

# ---------------------------------------------------------------- en-tête
st.title("📈 Dividendes | Opportunités d'achat")
st.caption(f"{len(df)} valeurs · affichage du {dt.datetime.now():%d/%m/%Y %H:%M} · "
           "données rafraîchies toutes les 10 min · à titre informatif, hors actualité et santé des valeurs")

nb_opp = int((df.signal == SIG_OPP).sum())
meilleure = df.loc[df.score.idxmax()] if df.score.notna().any() else None
k1, k2, k3, k4 = st.columns(4)
k1.metric("Valeurs suivies", len(df))
k2.metric("Opportunités", nb_opp)
k3.metric("Rendement actuel médian", f"{df.rend.median():.2%}" if df.rend.notna().any() else "n/a")
k4.metric("Meilleur score", f"{meilleure.nom} ({meilleure.score:.0f})" if meilleure is not None else "n/a")

tab_opp, tab_det, tab_vue, tab_tab = st.tabs(
    ["🎯 Opportunités", "🔎 Détail d'une valeur", "🗺️ Vue d'ensemble", "📋 Tableau complet"])

# ---------------------------------------------------------------- opportunités
with tab_opp:
    choix = st.multiselect("Signaux affichés", [SIG_OPP, SIG_SURV, SIG_ATT, SIG_NA],
                           default=[SIG_OPP, SIG_SURV])
    sel = df[df.signal.isin(choix)]
    if jours_max < 365:
        sel = sel[sel.jours.le(jours_max)]
    sel = sel.sort_values("score", ascending=False)

    if sel.empty:
        st.info("Aucune valeur ne correspond aux filtres actuels.")
    else:
        cols = st.columns(min(3, len(sel)))
        for col, (_, r) in zip(cols, sel.head(3).iterrows()):
            with col.container(border=True):
                st.markdown(f"**{r.nom}**  \n{r.signal}")
                st.metric("Score", f"{r.score:.0f} / 100", label_visibility="collapsed")
                st.caption(
                    f"Cours {r.cours:.2f} € ({r.vs_min:+.1%} vs plus bas des flashs)  \n"
                    f"Rendement {r.rend:.2%} (moyenne hist. {r.rend_hist:.2%})")
                if r.plus_bas:
                    st.caption("⭐ Au plus bas de la série de flashs")

        vue = pd.DataFrame({
            "Valeur": sel.nom, "Signal": sel.signal, "Score": sel.score,
            "Cours (€)": sel.cours, "vs plus bas (%)": sel.vs_min * 100,
            "vs moyenne flashs (%)": sel.vs_moy * 100, "Position (0 = bas)": sel.pos * 100,
            "Rendement actuel (%)": sel.rend * 100, "Rendement hist. (%)": sel.rend_hist * 100,
            "Écart rendement (pts)": sel.ecart * 100,
            "Prochain div. (estimé)": sel.prochain, "Jours": sel.jours,
        })
        st.dataframe(vue, hide_index=True, width="stretch", column_config={
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
            "Cours (€)": st.column_config.NumberColumn(format="%.2f"),
            "vs plus bas (%)": st.column_config.NumberColumn(format="%+.1f %%"),
            "vs moyenne flashs (%)": st.column_config.NumberColumn(format="%+.1f %%"),
            "Position (0 = bas)": st.column_config.NumberColumn(format="%.0f %%"),
            "Rendement actuel (%)": st.column_config.NumberColumn(format="%.2f %%"),
            "Rendement hist. (%)": st.column_config.NumberColumn(format="%.2f %%"),
            "Écart rendement (pts)": st.column_config.NumberColumn(format="%+.2f"),
            "Prochain div. (estimé)": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Jours": st.column_config.NumberColumn(format="%d"),
        })

    with st.expander("Comment est calculé le score ?"):
        st.markdown(
            "Le score (0 à 100) combine trois éléments, pondérés dans la barre latérale :\n"
            "- **Cours bas** : position du cours du jour dans la fourchette (plus bas / plus haut) "
            "de la série de flashs. Au plus bas = 100, au plus haut = 0.\n"
            f"- **Rendement vs sa moyenne** : rendement actuel comparé à la moyenne de ses rendements "
            f"historiques. +{AMPLITUDE_REND:.0%} ou plus = 100, −{AMPLITUDE_REND:.0%} ou moins = 0.\n"
            "- **Rendement absolu** : rang du rendement actuel parmi toutes les valeurs suivies.\n\n"
            "Une composante manquante (pas de flashs, pas d'historique) est ignorée et les autres sont "
            "repondérées. Le dernier dividende connu est celui de l'année la plus récente renseignée. "
            "Le prochain détachement est une **estimation** (date du dernier dividende + 1 an).")

# ---------------------------------------------------------------- détail
with tab_det:
    nom = st.selectbox("Valeur", df.nom.tolist())
    i = df.index[df.nom == nom][0]
    r = df.loc[i]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Cours", f"{r.cours:.2f} €", f"{r.vs_min:+.1%} vs plus bas", delta_color="inverse")
    c2.metric("Rendement actuel", f"{r.rend:.2%}" if pd.notna(r.rend) else "n/a")
    c3.metric("Rendement moyen hist.", f"{r.rend_hist:.2%}" if pd.notna(r.rend_hist) else "n/a",
              f"{r.ecart * 100:+.2f} pts" if pd.notna(r.ecart) else None)
    c4.metric("Score", f"{r.score:.0f} / 100" if pd.notna(r.score) else "n/a")
    st.markdown(f"**Signal :** {r.signal}")

    g1, g2 = st.columns(2)
    serie = flash.loc[i]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=serie.index, y=serie.values, mode="lines+markers",
                             connectgaps=True, name="Cours", line=dict(color="#4c78a8")))
    if pd.notna(r.f_moy):
        fig.add_hline(y=r.f_moy, line_dash="dash", line_color="gray",
                      annotation_text=f"Moyenne {r.f_moy:.2f}")
    couleur = COULEURS[0] if r.pos <= 0.2 else COULEURS[2] if r.pos <= 0.6 else COULEURS[4]
    fig.add_trace(go.Scatter(x=[serie.index[-1]], y=[r.cours], mode="markers", name="Aujourd'hui",
                             marker=dict(size=15, color=couleur, line=dict(width=2, color="white"))))
    fig.update_layout(title="Évolution des flashs de cours", height=380, showlegend=False,
                      margin=dict(l=10, r=10, t=50, b=10), yaxis_title="€")
    g1.plotly_chart(fig, width="stretch")

    ry = rend.loc[i]
    fig2 = go.Figure(go.Bar(
        x=ry.index, y=ry.values * 100,
        marker_color=["#4c78a8" if c == "Actuel" else "#bbbbbb" for c in ry.index],
        text=[("" if pd.isna(v) else f"{v:.2%}") for v in ry.values], textposition="outside"))
    if pd.notna(r.rend_hist):
        fig2.add_hline(y=r.rend_hist * 100, line_dash="dash", line_color="gray",
                       annotation_text="Moyenne hist.")
    fig2.update_layout(title="Rendement par année", height=380, yaxis_title="%",
                       margin=dict(l=10, r=10, t=50, b=10))
    g2.plotly_chart(fig2, width="stretch")

    if pd.notna(r.prochain):
        st.caption(f"Prochain détachement estimé : {r.prochain:%d/%m/%Y} (dans {int(r.jours)} jours)")

# ---------------------------------------------------------------- vue d'ensemble
with tab_vue:
    sc = df.dropna(subset=["pos", "ecart"]).copy()
    sc["x"], sc["y"] = sc.pos * 100, sc.ecart * 100
    fig = px.scatter(sc, x="x", y="y", color="signal", text="nom",
                     color_discrete_map={SIG_OPP: "#57bb8a", SIG_SURV: "#f4a261",
                                         SIG_ATT: "#9aa0a6", SIG_NA: "#cccccc"},
                     labels={"x": "Position du cours dans la fourchette des flashs (0 % = au plus bas)",
                             "y": "Rendement actuel − moyenne historique (pts)", "signal": ""})
    fig.update_traces(textposition="top center", marker=dict(size=10))
    fig.add_vline(x=50, line_dash="dot", line_color="gray")
    fig.add_hline(y=0, line_dash="dot", line_color="gray")
    fig.add_annotation(xref="paper", yref="paper", x=0.01, y=0.99, showarrow=False,
                       text="↖ zone d'achat : cours bas et rendement au-dessus de sa moyenne",
                       font=dict(color="#2e8b57"))
    fig.update_layout(height=560, margin=dict(l=10, r=10, t=30, b=10))
    st.plotly_chart(fig, width="stretch")

    h1, h2 = st.columns([6, 5])
    h1.subheader("Flashs de cours")
    h1.caption("Vert = cours bas pour la valeur, rouge clair = cours haut (échelle propre à chaque ligne)")
    h1.plotly_chart(heatmap(flash, df.nom, False, lambda v: f"{v:.2f}"), width="stretch")
    h2.subheader("Rendements")
    h2.caption("Vert = rendement élevé, rouge clair = rendement faible (échelle propre à chaque ligne)")
    h2.plotly_chart(heatmap(rend, df.nom, True, lambda v: f"{v:.2%}"), width="stretch")

# ---------------------------------------------------------------- tableau complet
with tab_tab:
    complet = df.drop(columns=["n_flash", "plus_bas"]).rename(columns={
        "nom": "Valeur", "cours": "Cours", "f_min": "Flash min", "f_max": "Flash max",
        "f_moy": "Flash moyen", "vs_min": "vs plus bas", "vs_moy": "vs moyenne", "pos": "Position",
        "rend": "Rendement actuel", "rend_hist": "Rendement hist.", "ecart": "Écart rendement",
        "prochain": "Prochain div. (estimé)", "jours": "Jours", "score": "Score", "signal": "Signal"})
    recherche = st.text_input("Rechercher une valeur")
    if recherche:
        complet = complet[complet["Valeur"].str.contains(recherche, case=False, na=False)]
    st.dataframe(complet.sort_values("Valeur"), hide_index=True, width="stretch")
    st.download_button("⬇️ Télécharger en CSV", complet.to_csv(index=False).encode("utf-8-sig"),
                       "dividendes_opportunites.csv", "text/csv")
