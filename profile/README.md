<img alt="A Kenyér – Több mint egy pékség..." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/banner.svg" width="100%">

<div align="center">

**Egy pékség, amely a saját szoftvereit is maga fejleszti.**<br>
Full-stack webalkalmazásokat építünk a mindennapi munkához, és a teljes infrastruktúrát is mi üzemeltetjük:<br>
a kódtól a release-ig, a backuptól a monitoringig.

</div>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stack-dark.svg">
  <img alt="Tech stack. Backend: Java 25, Spring Boot 4.1, Spring Security, SQLite. Frontend: Angular 22, TypeScript, Tailwind CSS 4. Testing: JUnit, Vitest, Playwright. Delivery: Docker, nginx, GitHub Actions, GHCR, cosign. Infrastructure: Debian 13, Ansible, Cloudflare. Security & quality: CodeQL, Dependabot, gitleaks, ansible-lint, ShellCheck." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stack-light.svg" width="100%">
</picture>

## ✦ Hogyan dolgozunk

**Security by default.** Secret soha nem kerül a kódba, minden hozzáférés a least privilege elvét követi, a container image-eket cosign-nal aláírjuk, és a szerver csak signed image-et futtat.

**Infrastructure as Code.** A szervereket Ansible playbookok állítják be és tartják karban; a tesztelés, a release, a deployment és a backup automatizált, manuális lépés nélkül.

**Pull request workflow.** Minden változás pull requestben érkezik, és csak zöld CI pipeline, CodeQL static analysis és secret scanning után kerül a `main` branchre. A commitok a Conventional Commits szabványt követik.

**Tested quality.** Unit, integration és end-to-end tesztek, commit SHA-ra és hash-re pinnelt dependency-k, a frissítéseket a Dependabot hozza.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stats-dark.svg">
  <img alt="Számokban: 3 repository, 91 commit, 74 merged PR, 479 workflow run." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/stats-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/languages-dark.svg">
  <img alt="A kód nyelvi megoszlása a GitHub statisztikája szerint." src="https://raw.githubusercontent.com/akenyer/.github/main/profile/assets/languages-light.svg" width="100%">
</picture>

<br>

<div align="center">

[Contributing guide](https://github.com/akenyer/.github/blob/main/CONTRIBUTING.md) · [Security policy](https://github.com/akenyer/.github/blob/main/SECURITY.md)

<sub>A repók privátak, csak a szervezet tagjai látják őket. A képeket a <code>scripts/profile-stats.py</code> generálja.</sub>

</div>
