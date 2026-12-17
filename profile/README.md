<div align="center">

<img src="https://avatars.githubusercontent.com/u/307480383?v=4" width="96" alt="A Kenyér logó">

# 🥖 A Kenyér

### *„Több mint egy pékség...”*

Saját fejlesztésű szoftverek, amelyek a pékség mindennapi munkáját segítik:<br>
a számlák nyilvántartásától a szerverig, amelyen mindez fut.

</div>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stats-dark.svg">
  <img alt="A Kenyér számokban: 15 kiadás, legutóbbi kiadás v1.8.1, 63 beolvasztott pull request, 222 automatikus backend-teszt." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stats-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/languages-dark.svg">
  <img alt="Nyelvek: TypeScript 63,6%, Java 30,1%, HTML 2,9%, CSS 1,5%, Jinja 0,9%, Shell 0,7%, JavaScript 0,3%, Dockerfile 0,1%." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/languages-light.svg" width="100%">
</picture>

## Mit építünk?

| Terület | Mit csinál? |
| --- | --- |
| 🧾 **Adminisztráció** | Webes felület számlákhoz, cégekhez, termékekhez, rendelésekhez, felhasználókhoz és jogosultságokhoz. |
| 🛠️ **Üzemeltetés** | A szerver automatizált, megerősített telepítése, frissítése, mentése és felügyelete. |

## Technológiák

| Terület | Eszközök |
| --- | --- |
| **Backend** | Java 25 · Spring Boot 4.1 · Spring Security · SQLite |
| **Frontend** | Angular 22 · TypeScript · Tailwind CSS 4 |
| **Tesztelés** | JUnit · Vitest · Playwright |
| **Szállítás** | Docker · nginx · GitHub Actions · GitHub Container Registry |
| **Üzemeltetés** | Debian 13 · Ansible · Cloudflare |
| **Minőség és biztonság** | CodeQL · Dependabot · gitleaks · ansible-lint |

## Hogyan dolgozunk?

- **Minden változás pull requestben érkezik**, és csak zöld CI, CodeQL-elemzés és titokkeresés után olvasztjuk be a `main` ágra.
- **Rögzített ellátási lánc**: a GitHub Actionök teljes commit SHA-ra, a Python-csomagok hash-re rögzítve, a függőségeket a Dependabot frissíti.
- **Kiszámítható kiadások**: a `main` a fejlesztői környezetbe kerül, az éles oldal csak címkézett kiadásból frissül, előtte automatikus mentéssel.
- **Magyar felület**, angol nyelvű kód és commitok.

<br>

<div align="center">

[Hozzájárulási útmutató](https://github.com/akenyer/.github/blob/main/CONTRIBUTING.md) · [Biztonsági irányelvek](https://github.com/akenyer/.github/blob/main/SECURITY.md)

<sub>A repók privátak, csak a szervezet tagjai látják őket. A statisztikákat a <code>scripts/profile-stats.py</code> rajzolja.</sub>

</div>
