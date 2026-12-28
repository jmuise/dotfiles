#!/usr/bin/env bash
# backup-docker-volumes.sh - back up Docker volumes to compressed, verified
# tar files, e.g. before replacing the Docker engine.
#
#   backup-docker-volumes.sh --list            show every volume; changes nothing
#   backup-docker-volumes.sh --all             back up every volume
#   backup-docker-volumes.sh --databases       back up volumes with a recognised database:
#                                              postgres, mysql, mongodb, redis, minio, sqlite
#   backup-docker-volumes.sh VOLUME...         back up the named volumes
#   options: --dest DIR   where to write (default ~/backups/docker-volumes/<time>)
#
# Volumes are mounted read-only in a throwaway container with no network. A
# volume used by a running container is refused, because copying a live
# database can produce a backup that does not restore: stop the container
# first. This script never stops a container or changes a volume.
#
# Each archive is read back in full and its entry count compared with the
# volume's before it gets its final name. File contents are not compared.
# Owners, modes and links are kept; extended attributes and ACLs are not, and
# sockets are left out. Backups can contain passwords and personal data. They
# are created readable only by you, but that has no effect under /mnt/c.
#
# Restore into a volume name that does not exist yet (a database needs the same major version that
# wrote it; see the "kind" column in MANIFEST.txt):
#   docker volume inspect NEW                  # must say "no such volume"
#   docker volume create NEW
#   gunzip -c VOLUME.tar.gz | docker run --rm -i --network none \
#     -v NEW:/volume debian:trixie tar -xpf - --numeric-owner -C /volume
#
# Exit: 0 all done, 1 something was refused or failed, 2 bad usage.

set -euo pipefail
umask 077

IMAGE="${DOTFILES_BACKUP_IMAGE:-debian:trixie}"

usage() { sed -n '2,/^$/{s/^# \{0,1\}//;p;}' "${BASH_SOURCE[0]}"; }
die() { echo "backup-docker-volumes: $*" >&2; exit 2; }

mode="" dest="" names=()
while (( $# )); do
  case "$1" in
    --list) mode=list ;;
    --all) mode=all ;;
    --databases) mode=databases ;;
    --dest) [[ -n "${2:-}" ]] || die "--dest needs a directory"; dest="$2"; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1 (see --help)" ;;
    *) names+=("$1") ;;
  esac
  shift
done
[[ -n "$mode" || ${#names[@]} -gt 0 ]] || { usage >&2; exit 2; }
[[ -z "$mode" || ${#names[@]} -eq 0 ]] || die "give either --$mode or volume names, not both"
docker info >/dev/null 2>&1 || die "can't reach the Docker engine"

# Checked first because `docker run -v NAME:...` would silently create it.
for v in "${names[@]}"; do
  docker volume inspect "$v" >/dev/null 2>&1 || die "no such volume: $v"
done
if (( ! ${#names[@]} )); then
  mapfile -t names < <(docker volume ls -q)
  (( ${#names[@]} )) || { echo "No volumes."; exit 0; }
fi

# One container looks at every volume: prints "name<TAB>KiB<TAB>kind".
mounts=()
for v in "${names[@]}"; do mounts+=(-v "$v:/v/$v:ro"); done
# shellcheck disable=SC2016 # expands inside the container
probe=$(docker run --rm --network none "${mounts[@]}" --entrypoint sh "$IMAGE" -c '
  cd /v
  for v in *; do
    has() { find "$v" -maxdepth "$1" -name "$2" 2>/dev/null | head -n 1; }
    kind=-
    f=$(has 4 PG_VERSION | head -n 1)
    if [ -n "$f" ]; then kind="postgres-$(head -c 8 "$f" | tr -dc 0-9.)"
    elif [ -n "$(has 2 ibdata1)" ]; then kind=mysql
    elif [ -n "$(has 2 WiredTiger)" ]; then kind=mongodb
    elif [ -n "$(has 2 dump.rdb)$(has 2 appendonlydir)" ]; then kind=redis
    elif [ -n "$(has 2 .minio.sys)" ]; then kind=minio
    elif [ -n "$(has 3 "*.sqlite*")$(has 3 "*.db")" ]; then kind=sqlite
    fi
    printf "%s\t%s\t%s\n" "$v" "$(du -sk "$v" | cut -f1)" "$kind"
  done')

users_of() { docker ps "$@" --format '{{.Names}}' | paste -sd, -; }
human() { numfmt --to=iec --from-unit=1024 "$1"; }

if [[ "$mode" == list ]]; then
  {
    printf 'VOLUME\tSIZE\tKIND\tCONTAINERS\n'
    while IFS=$'\t' read -r v kib kind; do
      running=$(users_of --filter "volume=$v")
      any=$(users_of -a --filter "volume=$v")
      printf '%s\t%s\t%s\t%s\n' "$v" "$(human "$kib")" "$kind" \
        "${running:+RUNNING: }${running:-${any:-none}}"
    done <<<"$probe"
  } | awk -F '\t' '
    { v[NR] = $1; z[NR] = $2; k[NR] = $3; c[NR] = $4
      if (length($1) > a) a = length($1)
      if (length($3) > b) b = length($3) }
    END { for (i = 1; i <= NR; i++) printf "%-*s  %6s  %-*s  %s\n", a, v[i], z[i], b, k[i], c[i] }'
  exit 0
fi

if [[ "$mode" == databases ]]; then
  probe=$(awk -F '\t' '$3 != "-"' <<<"$probe")
  [[ -n "$probe" ]] || { echo "No volumes with a database found."; exit 0; }
fi

dest="${dest:-$HOME/backups/docker-volumes/$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$dest"
# Uncompressed size is the worst case for what the archives need.
need=$(awk -F '\t' '{s += $2} END {print s + 0}' <<<"$probe")
free=$(df -Pk "$dest" | awk 'NR == 2 {print $4}')
(( need < free )) || die "not enough space in $dest: may need $(human "$need"), $(human "$free") free"

manifest="$dest/MANIFEST.txt"
[[ -e "$manifest" ]] || printf 'volume\tkind\tentries\tsha256\n' >"$manifest"
partial=""
trap '[[ -z "$partial" ]] || rm -f -- "$partial"' EXIT

failed=0
while IFS=$'\t' read -r v kib kind; do
  out="$dest/$v.tar.gz"
  if [[ -e "$out" ]]; then
    echo "SKIP   $v: $out already exists" >&2; failed=1; continue
  fi
  # Again, right before use: a volume removed since the start would be silently
  # recreated by `docker run -v`, and its empty archive would look fine.
  if ! docker volume inspect "$v" >/dev/null 2>&1; then
    echo "FAILED $v: the volume no longer exists" >&2; failed=1; continue
  fi
  running=$(users_of --filter "volume=$v")
  if [[ -n "$running" ]]; then
    echo "SKIP   $v: in use by running container(s) $running - stop them first" >&2
    failed=1; continue
  fi
  echo "backup $v ($(human "$kib"), $kind)"
  partial="$out.partial"
  run=(docker run --rm --network none -v "$v:/volume:ro" --entrypoint)
  # </dev/null: keep docker away from the list this loop is reading.
  if "${run[@]}" tar "$IMAGE" -C /volume --numeric-owner -cf - . </dev/null | gzip >"$partial" \
     && want=$("${run[@]}" sh "$IMAGE" -c 'find /volume ! -type s -printf x | wc -c' </dev/null) \
     && got=$(tar -tzf "$partial" --quoting-style=escape | wc -l) \
     && [[ "$got" -eq "$want" ]] \
     && running=$(users_of --filter "volume=$v") && [[ -z "$running" ]]; then
    mv -- "$partial" "$out"
    printf '%s\t%s\t%s\t%s\n' "$v" "$kind" "$got" "$(sha256sum <"$out" | cut -d' ' -f1)" >>"$manifest"
  else
    rm -f -- "$partial"
    echo "FAILED $v: incomplete, or a container started using it; nothing kept" >&2
    failed=1
  fi
  partial=""
done <<<"$probe"

echo
echo "Backups are in $dest"
(( ! failed )) || echo "Some volumes were NOT backed up (see above)." >&2
exit "$failed"
