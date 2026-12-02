#!/usr/bin/env bash
# Test de check-image-closure.sh et image-manifest.py, dans les deux sens,
# sur des images temoins minuscules construites ici (Docker requis).
set -euo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; S="$R/scripts"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0
ok()   { echo "ok   $*"; }
ko()   { echo "FAIL $*"; fail=1; }

docker build -q -t hci-closure-ok "$R/tests/fixtures/closure-ok" >/dev/null
docker build -q -t hci-closure-ko "$R/tests/fixtures/closure-ko" >/dev/null

# --- cloture ---
if "$S/check-image-closure.sh" hci-closure-ok >"$T/c1" 2>&1; then ok "cloture complete acceptee"; else ko "cloture complete refusee"; cat "$T/c1"; fi
if "$S/check-image-closure.sh" hci-closure-ko >"$T/c2" 2>&1; then ko "cloture trouee acceptee"; cat "$T/c2"
elif grep -q 'libssl' "$T/c2"; then ok "cloture trouee refusee (libssl manquante nommee)"
else ko "cloture trouee refusee sans nommer libssl"; cat "$T/c2"; fi
if "$S/check-image-closure.sh" hci-image-qui-nexiste-pas >"$T/c3" 2>&1; then ko "image introuvable acceptee"; else ok "image introuvable refusee"; fi

# --- manifeste ---
"$S/image-manifest.py" --generate hci-closure-ok -o "$T/m" >/dev/null
if "$S/image-manifest.py" --check hci-closure-ok -m "$T/m" >"$T/m1" 2>&1; then ok "manifeste identique accepte"; else ko "manifeste identique refuse"; cat "$T/m1"; fi
# Meme image + un fichier : la derive doit echouer.
printf 'FROM hci-closure-ok\nCOPY extra /etc/extra\n' > "$T/Dockerfile"; echo x > "$T/extra"
docker build -q -t hci-closure-plus "$T" >/dev/null
if "$S/image-manifest.py" --check hci-closure-plus -m "$T/m" >"$T/m2" 2>&1; then ko "fichier ajoute non detecte"; cat "$T/m2"
elif grep -q 'etc/extra' "$T/m2"; then ok "fichier ajoute detecte (etc/extra nomme)"
else ko "derive refusee sans nommer etc/extra"; cat "$T/m2"; fi

# --- rapport (--report) : lu sur le manifeste, jamais sur l'image ---
if "$S/image-manifest.py" --report -m "$T/m" --name hci-closure-ok >"$T/r" 2>&1 \
   && grep -q 'hci-closure-ok' "$T/r" && grep -q 'bin/busybox' "$T/r" && grep -q -i 'elf' "$T/r"; then
  ok "rapport Markdown : nom, fichier ELF et busybox presents"
else ko "rapport incomplet"; cat "$T/r"; fi
if "$S/image-manifest.py" --report -m "$T/absent" >"$T/r2" 2>&1; then ko "rapport sur un manifeste absent accepte"; else ok "rapport sur un manifeste absent refuse"; fi

# --- PIE (2026-12-01) ---
# Un executable dynamique non-PIE (ET_EXEC + PT_INTERP) perd l'ASLR de son
# code : c'est un oubli de -pie au link, jamais un choix -- alerte absolue.
# Un executable STATIQUE non-PIE (le Go CGO_ENABLED=0 du parc) est admis : le
# static-pie exigerait cgo. Le manifeste n'a pas a le declarer.
mkdir -p "$T/pie"
printf 'int main(void){return 0;}\n' > "$T/pie/m.c"
cat > "$T/pie/Dockerfile" <<'EOF'
FROM alpine:3.24@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6 AS cc
RUN apk add --no-cache gcc musl-dev >/dev/null
COPY m.c /m.c
RUN gcc -no-pie -o /dyn-nopie /m.c && gcc -static -no-pie -o /static-nopie /m.c
FROM scratch AS dyn
COPY --from=cc /lib/ld-musl-x86_64.so.1 /lib/ld-musl-x86_64.so.1
COPY --from=cc /dyn-nopie /usr/local/bin/svc
CMD ["/usr/local/bin/svc"]
FROM scratch AS static
COPY --from=cc /static-nopie /usr/local/bin/init
CMD ["/usr/local/bin/init"]
EOF
docker build -q --target dyn    -t hci-pie-dyn    "$T/pie" >/dev/null
docker build -q --target static -t hci-pie-static "$T/pie" >/dev/null
"$S/image-manifest.py" --generate hci-pie-dyn -o "$T/mp" >"$T/p1" 2>&1 || true
if "$S/image-manifest.py" --check hci-pie-dyn -m "$T/mp" >"$T/p2" 2>&1; then ko "executable dynamique non-PIE accepte"; cat "$T/p2"
elif grep -q 'non-PIE.*usr/local/bin/svc' "$T/p2"; then ok "executable dynamique non-PIE refuse (nomme)"
else ko "non-PIE refuse sans le nommer"; cat "$T/p2"; fi
"$S/image-manifest.py" --generate hci-pie-static -o "$T/ms" >/dev/null 2>&1 || true
if "$S/image-manifest.py" --check hci-pie-static -m "$T/ms" >"$T/p3" 2>&1; then ok "executable statique non-PIE (Go) admis"
else ko "executable statique non-PIE refuse"; cat "$T/p3"; fi
if "$S/image-manifest.py" --check hci-closure-ok -m "$T/m" >/dev/null 2>&1; then ok "busybox PIE toujours admis"
else ko "busybox PIE refuse"; fi

docker rmi -f hci-closure-ok hci-closure-ko hci-closure-plus hci-pie-dyn hci-pie-static >/dev/null 2>&1 || true
exit $fail
