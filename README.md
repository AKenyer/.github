# .github

Az akenyer szervezet közös beállításai.

| Fájl | Szerep |
| --- | --- |
| `profile/README.md` | A szervezet nyilvános profiloldala (github.com/akenyer). |
| `profile/assets/`, `scripts/profile-stats.py` | A profil képei és az őket rajzoló szkript (`python3 scripts/profile-stats.py`). |
| `SECURITY.md` | Biztonsági irányelvek és a sérülékenységek bejelentése. |
| `pull_request_template.md` | Pull request sablon a belső változásokhoz. |
| `CODEOWNERS` | Ennek a repónak a felelősei. |
| `LICENSE` | Zárt forráskód, minden jog fenntartva. |

A `profile/` és a `scripts/` mappa, a `CODEOWNERS` és a `LICENSE` kivételével ezek alapértelmezett fájlok: a GitHub minden olyan repóban ezeket használja, amelynek nincs saját példánya. Ha egy repónak egyedi szabály kell, tegye a saját fájlját a gyökerébe vagy a `.github/` mappájába.

A szervezet nem fogad külső hozzájárulást és issue-t: az issue-k minden repóban ki vannak kapcsolva, és ebben a repóban pull requestet csak a közreműködők nyithatnak. Biztonsági hibát a `SECURITY.md` szerint, privátban lehet jelezni.

A repó nyilvános, mert a GitHub csak nyilvános `.github` repóból veszi az alapértelmezett fájlokat. Ezért ne kerüljön bele belső információ: szervernév, IP-cím, titok.
