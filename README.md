# Dashboard Dividendes | Opportunités d'achat

Application Streamlit qui lit ta feuille Google Sheets « Dividendes » et met en avant les
valeurs dont le cours est bas par rapport aux flashs précédents et dont le rendement est
supérieur à sa moyenne historique.

## Mise en ligne (sans rien installer en local)

### 1. Autoriser la lecture du classeur
Dans Google Sheets : **Partager → Accès général → Tous les utilisateurs disposant du lien → Lecteur**.
Aucune publication sur le Web n'est nécessaire : l'app lit le classeur à partir de son identifiant
(`1rxc_VRspPYKoW5KeKaj4E7o_hGzjd07CEJbwNqaaqd0`) et de l'onglet « Dividendes ».

> Toute personne qui connaît cet identifiant peut lire le classeur : ne le mets jamais dans le code
> ni sur GitHub, uniquement dans les *secrets* (étape 3).

Recommandé : note aussi le **gid** de l'onglet (le nombre après `gid=` dans l'URL du classeur quand
l'onglet « Dividendes » est ouvert). Il permet une lecture brute qui conserve les dates des flashs.

### 2. Créer le dépôt GitHub
Crée un dépôt (privé possible), puis ajoute ces fichiers : `app.py`, `requirements.txt`,
`.gitignore`, `README.md`. Depuis l'interface web de GitHub : **Add file → Upload files**.

### 3. Déployer sur Streamlit Community Cloud
1. Va sur https://share.streamlit.io et connecte ton compte GitHub.
2. **Create app** → choisis le dépôt, la branche et `app.py`.
3. **Advanced settings → Secrets**, colle :
   ```toml
   SHEET_ID = "1rxc_VRspPYKoW5KeKaj4E7o_hGzjd07CEJbwNqaaqd0"
   SHEET_NAME = "Dividendes"
   SHEET_GID = "le_gid_de_l_onglet"
   ```
4. **Deploy**.

Les données sont relues toutes les 10 minutes (bouton « Actualiser » dans la barre latérale pour forcer).
Pour restreindre l'accès à l'app, utilise les réglages de partage de l'app dans Streamlit Cloud.

## Mise à jour des données
Rien à faire dans le dashboard : il lit la feuille. Les cours `GOOGLEFINANCE` du classeur
se mettent à jour d'eux-mêmes (avec le délai habituel de Google, quelques minutes).
Quand tu ajoutes un nouveau « flash », ajoute-le dans la feuille et ajuste `FLASH_DEBUT` / `FLASH_FIN` dans `app.py`.

## Si la structure de la feuille change
Tout est dans le bloc **CONFIGURATION** en haut de `app.py` (lettres de colonnes, années, lignes).

## Test en local (optionnel)
```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # puis mettre ton lien
streamlit run app.py
```
