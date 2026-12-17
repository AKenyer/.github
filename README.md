# .github

Az akenyer szervezet közös beállításai.

| Fájl | Szerep |
| --- | --- |
| `profile/README.md` | A szervezet nyilvános profiloldala (github.com/akenyer). |
| `profile/content.json` | A profil szövegei; a README-t és a képeket a `scripts/profile.py` generálja belőle és a repók metaadataiból. |
| `profile/assets/`, `scripts/profile.py` | A profil képei és az őket naponta újrarajzoló generátor (a `Profile` workflow futtatja; részletek az `AGENTS.md`-ben). |
| `AGENTS.md` | A repó felépítése, parancsai és szabályai. |
| `SECURITY.md` | Biztonsági irányelvek és a sérülékenységek bejelentése. |
| `pull_request_template.md` | Pull request sablon a belső változásokhoz. |
| `CODEOWNERS` | Ennek a repónak a felelősei. |
| `LICENSE` | Zárt forráskód, minden jog fenntartva. |

A `SECURITY.md` és a `pull_request_template.md` alapértelmezett fájlok: a GitHub minden olyan repóban ezeket használja, amelynek nincs saját példánya. Ha egy repónak egyedi szabály kell, tegye a saját fájlját a gyökerébe vagy a `.github/` mappájába.

A szervezet nem fogad külső hozzájárulást és issue-t: az issue-k minden repóban ki vannak kapcsolva, és ebben a repóban pull requestet csak a közreműködők nyithatnak. Biztonsági hibát a `SECURITY.md` szerint, privátban lehet jelezni.

A repó nyilvános, mert a GitHub csak nyilvános `.github` repóból veszi az alapértelmezett fájlokat. Ezért ne kerüljön bele belső információ: szervernév, IP-cím, titok.
