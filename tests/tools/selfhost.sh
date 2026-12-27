#!/usr/bin/env bash
# Follows docs/self-hosting.md and the pages next to it, in containers on this computer. It runs the commands as they are in the guide, taken out of it, with two real devices.
# selfhost.sh FOLDER [PART…]   Works in a new folder inside FOLDER. Parts: docker domain compose proxies file service root voice arm. Without one, all of them, at the same time.
# Needs Docker, curl and openssl. What it makes is called lwhost-… and goes away at the end. It uses the ports 28010 to 28079 on this computer only.
set -euo pipefail
here=$(cd "$(dirname "$0")/../.." && pwd)
system_image() {  # a Debian that starts like a computer
  docker image inspect lwhost-systemd > /dev/null 2>&1 || printf 'FROM debian:13-slim\nRUN apt-get update -qq && apt-get install -yqq --no-install-recommends systemd sudo curl procps > /dev/null && useradd -m sam && echo "sam ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/sam\nSTOPSIGNAL SIGRTMIN+3\nCMD ["/lib/systemd/systemd"]\n' | docker build -q -t lwhost-systemd - > /dev/null
}
if [ "${2:-}" = "" ]; then
  mkdir -p "$1"; logs=$(mktemp -d "$(cd "$1" && pwd)/selfhost-XXXXXX"); failed=0; declare -A at
  docker build -q -t lwhost-image --build-arg VERSION=1.2.3 "$here/server" > /dev/null; system_image
  for p in docker domain compose proxies file service root voice arm; do "$0" "$logs" $p > "$logs/$p.log" 2>&1 & at[$p]=$!; done
  for p in "${!at[@]}"; do if wait "${at[$p]}"; then echo "ok      $p"; else echo "FAILED  $p"; tail -40 "$logs/$p.log"; failed=1; fi; done
  docker image rm lwhost-image lwhost-systemd > /dev/null 2>&1 || true
  exit $failed
fi
part=$2; work=$(mktemp -d "$(cd "$1" && pwd)/$part-XXXXXX"); cd "$work"; mkdir devices
export TMPDIR=$work
[ -n "$(docker images -q lwhost-image)" ] || docker build -q -t lwhost-image --build-arg VERSION=1.2.3 "$here/server" > /dev/null
docs=$here/docs; box=lwhost-$part
clean() {
  docker ps -aq --filter "name=^$box" | xargs -r docker rm -fv > /dev/null 2>&1 || true
  docker volume ls -q --filter "name=^$box" | xargs -r docker volume rm > /dev/null 2>&1 || true
  docker network rm $box > /dev/null 2>&1 || true
  docker run --rm -v "$work:/w" --entrypoint librewispr-server lwhost-image version > /dev/null 2>&1 || true
}
clean; trap clean EXIT
devices() { "$here/.venv/bin/python" "$here/tests/tools/selfhost.py" "$1" "$work/devices" "${@:2}"; }
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
up() { curl -sf --retry 40 --retry-all-errors --retry-delay 1 --max-time 60 "$1"; echo; }
guide() {  # guide PAGE "TEXT" [N]: the Nth block of code after the first line that begins with TEXT
  local out; out=$(awk -v from="$2" -v n="${3:-1}" 'index($0, from) == 1 {on = 1} on && /^ *```/ {k++; next} on && k == 2 * n - 1 {print} on && k >= 2 * n {exit}' "$docs/$1.md")
  [ -n "$out" ] || { echo "The guide $1 has no commands after \"$2\"" >&2; return 1; }
  printf '%s\n' "$out"
}
real() {  # what has to differ on this computer: the names, the ports, and where the image comes from
  sed -E "s#ghcr.io/librewispr-org/librewispr-server#lwhost-image#g; s#--name librewispr#--name $box#; s#-v librewispr:#-v $box:#; s#(docker (logs|stop|start|rm -f|exec|exec -i)|--volumes-from) librewispr( |\$)#\1 $box\3#g; s#^docker pull#echo not here: docker pull#; s#~/librewispr#$work/nights#g; ${change:-}"
}
run() { real > commands; echo; sed 's/^/$ /' commands; bash -euo pipefail commands; }
link() { grep -o 'sotto:setup[^ ]*' | tail -1 | tr -d '\r'; }

ca() {  # a certificate authority of our own that behaves like Let's Encrypt, in the network $box
  docker network create $box > /dev/null
  docker create --name $box-look ghcr.io/letsencrypt/pebble:latest > /dev/null
  docker cp -q $box-look:/test/certs/pebble.minica.pem ca.pem; docker cp -q $box-look:/test/config/pebble-config.json pebble.json; docker rm $box-look > /dev/null
  sed -i 's/"httpPort": [0-9]*/"httpPort": 80/; s/"tlsPort": [0-9]*/"tlsPort": 443/' pebble.json; chmod 644 ca.pem pebble.json
  docker run -d --name $box-ca --network $box --network-alias pebble -e PEBBLE_VA_NOSLEEP=1 -v "$PWD/pebble.json:/c.json:ro" -p "127.0.0.1:$1:15000" ghcr.io/letsencrypt/pebble:latest -config /c.json > /dev/null
  for _ in $(seq 40); do curl -sfk "https://127.0.0.1:$1/roots/0" > root.pem && break; sleep 0.5; done
}

computer() {  # one that isn't in the internet, with the server's file in sam's home
  system_image
  docker network create --internal $box > /dev/null                    # it must not ask the real Let's Encrypt
  docker run -d --name $box --network $box --cgroupns=private --security-opt writable-cgroups=true --tmpfs /run --tmpfs /run/lock --tmpfs /tmp:exec lwhost-systemd > /dev/null
  for _ in $(seq 40); do docker exec $box systemctl is-system-running > /dev/null 2>&1 && break; sleep 0.5; done
  local id; id=$(docker create lwhost-image); docker cp -q "$id:/usr/local/bin/librewispr-server" got; docker rm "$id" > /dev/null; chmod 755 got; docker cp -q got $box:/home/sam/librewispr-server
}
sam() { docker exec -u sam -w /home/sam $box bash -euo pipefail -c "$1"; }

root() { docker exec -w /root $box bash -c "$1"; }
evil() { docker exec -u "$1" $box bash -c "$2"; }
state() { root 'find / -xdev \( -path /proc -o -path /sys -o -path /run -o -path /tmp -o -path /var/lib/librewispr-server -o -path /var/lib/librewispr-voice -o -path /home/sam -o -path /var/log -o -path /var/lib/systemd -o -path /root/mine \) -prune -o -printf "%p %i %U:%G %m %s %C@ %l\n" | grep -v -e "^/usr/local/bin/librewispr-" -e "^/home/sam" -e "^/usr/local/bin [0-9]" -e "^/etc/systemd/system" -e "^/root [0-9]" -e "^/etc/.pwd.lock" -e "^/var/lib [0-9]" -e "^/ " | sort'; }

case $part in
docker)
  change='s#lwhost-image$#lwhost-image --listen 127.0.0.1:28010#'
  say "At home"
  guide self-hosting "At home:" | run
  up http://127.0.0.1:28010 > page.html; grep -q "server is running" page.html
  guide self-hosting "This shows the link" | run | tee said.txt
  devices setup "$(link < said.txt)"
  docker top $box -o pid,uid,args; [ "$(docker top $box -o pid,uid | awk 'END {print $2}')" = 10001 ]
  say "Ten thousand dictations"
  devices many
  docker stats --no-stream --format '{{.MemUsage}}' $box
  docker logs $box > server.log 2>&1; if grep -E '127\.0\.0\.1:[0-9]{5}.*(GET|POST)|"(GET|POST)"' server.log; then exit 1; else echo "it doesn't write down who asks for what"; fi
  say "Backups"
  change=''
  guide self-hosting-upkeep "## Backups" | run
  guide self-hosting-upkeep "Every night" | sed 's/^0 4 \* \* \* //; s/\\%/%/g' | run; ls nights
  guide self-hosting-upkeep "**Is a backup any good?**" | run
  devices change                                                       # something changes after the backup
  if docker run --rm -i --volumes-from $box lwhost-image restore - < librewispr.db; then exit 1; else echo "refused while it runs, as it should be"; fi
  guide self-hosting-upkeep "**Restore one:**" | run
  up http://127.0.0.1:28010/health
  devices healed
  say "An update"
  guide self-hosting-upkeep "**Docker:** remove" | run
  change='s#lwhost-image$#lwhost-image --listen 127.0.0.1:28010#'; guide self-hosting "At home:" | run
  up http://127.0.0.1:28010/health
  devices stolen
  docker exec $box librewispr-server remove "$(docker exec $box librewispr-server accounts | grep ended | cut -d' ' -f1)"  # what the server does by itself after 30 days
  devices same
  say "More people"
  change=''
  guide self-hosting-upkeep "Everybody has an account" | run | tee said.txt; [ -n "$(link < said.txt)" ]
  guide self-hosting-upkeep "This lists the accounts" | run | tee said.txt; grep -q "^1 account" said.txt
  change="s#NUMBER#$(grep -oEm1 '^[0-9a-f]{32}' said.txt)#"; guide self-hosting-upkeep "To delete an account" | run
  [ "$(docker exec $box librewispr-server accounts)" = "0 accounts" ]
  say "A container without any rights"
  docker rm -f $box > /dev/null
  docker run -d --name $box -p 127.0.0.1:28010:8000 -v $box-tight:/data $(grep -o -- '--user 10001.*no-new-privileges' "$docs/self-hosting-upkeep.md") lwhost-image > /dev/null
  up http://127.0.0.1:28010/health;;

domain)
  ca 28020
  change="s#-p 80:80 -p 443:443#--network $box --network-alias sync.localhost -p 127.0.0.1:28021:80 -p 127.0.0.1:28022:443 -p [::1]:28022:443 -e LIBREWISPR_ACME_DIRECTORY=https://pebble:14000/dir -e LIBREWISPR_ACME_CA=/ca.pem -v $work/ca.pem:/ca.pem:ro#; s#sync.example.com#sync.localhost#"
  say "With a domain name"
  guide self-hosting "With a domain name:" | run
  export SSL_CERT_FILE=$work/root.pem
  for _ in $(seq 40); do curl -sf --cacert root.pem https://sync.localhost:28022/health && break; sleep 0.5; done
  docker logs $box | tee said.txt; grep -q "HTTPS works for sync.localhost" said.txt
  devices setup "$(link < said.txt | sed 's/sync.localhost/sync.localhost%3A28022/')"
  [ "$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -H 'Host: sync.localhost' http://127.0.0.1:28021/x)" = "301 https://sync.localhost/x" ] && echo "http leads to https"
  docker restart $box > /dev/null; up https://sync.localhost:28022/health; [ "$(docker logs $box-ca 2>&1 | grep -c 'Issued certificate')" = 1 ] && echo "the certificate was kept"
  devices same;;

compose)
  ca 28030
  mkdir set; cd set; mkdir data                                        # a folder of the user's own, as many people make it
  guide self-hosting "Save this as" 1 | sed 's/sync.example.com/sync.localhost/; s#ghcr.io/librewispr-org/librewispr-server#lwhost-image#' | tee compose.yaml
  cat > here.yaml <<Y
services:
  librewispr:
    container_name: $box
    ports: !override ["127.0.0.1:28031:80", "127.0.0.1:28032:443", "[::1]:28032:443"]
    environment: {LIBREWISPR_ACME_DIRECTORY: "https://pebble:14000/dir", LIBREWISPR_ACME_CA: /ca.pem}
    volumes: ["$work/ca.pem:/ca.pem:ro"]
    networks: {default: {aliases: [sync.localhost]}}
networks: {default: {name: $box, external: true}}
Y
  cmp <(sed 's/sync.example.com/sync.localhost/; s#ghcr.io/librewispr-org/librewispr-server#lwhost-image#' "$here/server/compose.yaml") compose.yaml && echo "the same as server/compose.yaml"
  export COMPOSE_FILE=compose.yaml:here.yaml COMPOSE_PROJECT_NAME=$box SSL_CERT_FILE=$work/root.pem
  guide self-hosting "Save this as" 2 | run
  for _ in $(seq 40); do curl -sf --cacert ../root.pem https://sync.localhost:28032/health && break; sleep 0.5; done
  docker compose logs --no-log-prefix > said.txt; devices setup "$(link < said.txt | sed 's/sync.localhost/sync.localhost%3A28032/')"
  [ "$(stat -c %u data/sync.db)" = "$(id -u)" ] && echo "the files belong to whoever made the folder"
  guide self-hosting-upkeep "**Docker Compose:**" | sed 's/^docker compose pull/echo not here: docker compose pull/' | run
  docker compose exec -T librewispr librewispr-server accounts
  devices same
  docker compose down -v;;

proxies)
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 2 -subj /CN=localhost -addext "subjectAltName=DNS:localhost" -keyout key.pem -out cert.pem 2> /dev/null
  chmod 644 key.pem; export SSL_CERT_FILE=$work/cert.pem
  change='s#127.0.0.1:8000:8000#127.0.0.1:28040:8000#; s#https://sync.example.com#https://localhost:28041#'
  guide self-hosting-https "## Behind a proxy" | run
  up http://127.0.0.1:28040/health
  proxy=(docker run -d --name $box-proxy --memory 128m -v "$work/cert.pem:/tls/cert.pem:ro" -v "$work/key.pem:/tls/key.pem:ro")
  try() { up "$1/health" || { docker logs $box-proxy; exit 1; }; if [ -e set ]; then devices move "$1"; else devices setup "$(docker logs $box | link)"; touch set; fi; docker rm -f $box-proxy > /dev/null; }
  say "nginx"
  guide self-hosting-https "**nginx**" | sed 's/listen 443/listen 127.0.0.1:28041/; s/server_name .*/server_name localhost;/; s#/etc/letsencrypt.*fullchain.pem#/tls/cert.pem#; s#/etc/letsencrypt.*privkey.pem#/tls/key.pem#; s/:8000/:28040/' | tee nginx.conf
  "${proxy[@]}" --network host -v "$work/nginx.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine > /dev/null
  try https://localhost:28041
  say "Caddy"
  { printf '{\n    admin off\n    auto_https disable_redirects\n}\n'; guide self-hosting-https "**Caddy**" | sed 's/^sync.example.com {/https:\/\/localhost:28042 {\n    tls \/tls\/cert.pem \/tls\/key.pem/; s/:8000/:28040/'; } | tee Caddyfile
  "${proxy[@]}" --network host -v "$work/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine > /dev/null
  try https://localhost:28042
  say "Traefik"
  docker exec $box librewispr-server backup - > copy.db; docker network create $box > /dev/null; mkdir data
  guide self-hosting-https "**Traefik**" | sed "s#ghcr.io/librewispr-org/librewispr-server#lwhost-image#; s/sync.example.com/localhost/g; s/^    external: true/    external: true\n    name: $box/; s/^    restart:.*/&\n    container_name: $box-behind/" | tee compose.yaml
  docker run --rm -i -v "$PWD/data:/data" lwhost-image restore - < copy.db
  docker compose -p $box up -d
  printf 'tls: {certificates: [{certFile: /tls/cert.pem, keyFile: /tls/key.pem}]}\n' > tls.yaml
  "${proxy[@]}" --network $box -p 127.0.0.1:28043:443 -v /var/run/docker.sock:/var/run/docker.sock:ro -v "$work/tls.yaml:/tls.yaml:ro" traefik:v3 \
    --entrypoints.websecure.address=:443 --providers.docker=true --providers.docker.exposedbydefault=false "--providers.docker.constraints=Label(\`com.docker.compose.project\`,\`$box\`)" --providers.file.filename=/tls.yaml \
    --certificatesresolvers.letsencrypt.acme.tlschallenge=true --certificatesresolvers.letsencrypt.acme.storage=/acme.json > /dev/null
  try https://localhost:28043
  docker compose -p $box down > /dev/null;;

file)  # as somebody without rights, in systems that have almost nothing in them
  id=$(docker create lwhost-image); docker cp -q "$id:/usr/local/bin/librewispr-server" got; docker rm "$id" > /dev/null; ls -la got; cp got linux-x64
  for system in alpine:latest debian:13-slim ubuntu:20.04 fedora:latest; do
    say "$system"
    # the commands of the guide, with the file from here in place of the download
    guide self-hosting "It runs on every GNU/Linux system" | sed "s#^wget .*#cp /linux-x64 librewispr-server#; s#^\./librewispr-server#timeout 3 ./librewispr-server || true#" > in.sh
    printf './librewispr-server --listen :8000 > said & sleep 1; ./librewispr-server health && echo answers; ./librewispr-server invite; ./librewispr-server backup b.db && ./librewispr-server check b.db; kill %%1; ls -la ~/.local/share/librewispr-server\n' >> in.sh
    docker run --rm --name "$box-$RANDOM" --user 1234:1234 -e HOME=/tmp -w /tmp -v "$work/linux-x64:/linux-x64:ro" -v "$work/in.sh:/in.sh:ro" "$system" sh /in.sh | tee said.txt
    grep -q "^answers" said.txt; [ "$(grep -c 'sotto:setup?server=http%3A%2F%2F1[0-9.]*%3A8000&invite=' said.txt)" = 2 ]
  done;;

service)
  computer
  say "Tried first as oneself"
  docker exec -d -u sam -w /home/sam $box sh -c './librewispr-server > said 2>&1'; sleep 1
  sam 'cat said' > said.txt; devices setup "$(link < said.txt)"
  if sam 'sudo ./librewispr-server install' 2> wrong.txt; then exit 1; else cat wrong.txt; fi
  sam 'pkill librewispr-serv; sleep 1'
  say "Then as a service"
  guide self-hosting "To let it start with the computer" > commands; cat commands; sam "$(cat commands)" | tee said.txt
  grep -q "comes along" said.txt; if grep "invite=" said.txt; then exit 1; fi
  devices same
  sam 'curl -sf http://localhost:8000/health; sudo systemctl is-enabled librewispr-server; ps -o user:20,args -C librewispr-server; sudo librewispr-server accounts; sudo librewispr-server backup b.db; sudo ls -la /var/lib/librewispr-server b.db'
  [ "$(docker exec $box ps -o user:20= -C librewispr-server | tr -d ' ')" = librewispr-server ]
  [ "$(docker exec $box find /var/lib/librewispr-server -not -user librewispr-server | wc -l)" = 0 ] && echo "nothing in there belongs to root"
  if sam './librewispr-server invite' 2> wrong.txt; then exit 1; else cat wrong.txt; fi
  say "After a restart of the computer"
  docker restart -t 5 $box > /dev/null; for _ in $(seq 40); do sam './librewispr-server health; curl -sf http://localhost:8000/health' 2> /dev/null && break; sleep 0.5; done
  say "Restore"
  sam "$(grep -o 'sudo systemctl stop librewispr-server' "$docs/self-hosting-upkeep.md"); sudo librewispr-server backup - > librewispr.db; $(grep -o 'sudo librewispr-server restore librewispr.db' "$docs/self-hosting-upkeep.md"); $(grep -o 'sudo systemctl start librewispr-server' "$docs/self-hosting-upkeep.md"); sleep 1; curl -sf http://localhost:8000/health"
  say "With a domain name, and again as an update"
  sed -n '/func (s \*Settings) whenCertified/,/^}/p' "$here/server/service.go" | grep -q "range 60"   # it waits half a minute for a certificate that can't come here
  sam 'sudo ./librewispr-server install --domain sync.example.com' | tee said.txt; grep -q "There is no certificate" said.txt; grep -q "Address   https://sync.example.com" said.txt
  sam 'curl -sf http://localhost/health; ps -o user:20=,args= -C librewispr-server'
  docker exec $box grep -q 'ExecStart=/usr/local/bin/librewispr-server "--domain=sync.example.com"' /etc/systemd/system/librewispr-server.service
  sam 'sudo ./librewispr-server install --url https://sync.example.com' | tee said.txt; docker exec $box grep ExecStart /etc/systemd/system/librewispr-server.service
  guide self-hosting "To let it start with the computer" > commands; sam "$(cat commands)" > said.txt; grep -q "https://sync.example.com" said.txt && echo "an update keeps the settings"
  say "And away again"
  sam 'sudo librewispr-server uninstall; ls /usr/local/bin; sudo ls /var/lib/librewispr-server'
  say "From the beginning"
  sam 'sudo rm -r /var/lib/librewispr-server ~/.local/share/librewispr-server; sudo ./librewispr-server install' | tee said.txt
  grep -q 'sotto:setup?server=http%3A%2F%2F172[0-9.]*%3A8000&invite=' said.txt; rm devices/* -r; devices setup "$(link < said.txt)";;

root)  # whoever has the service's user, or sam's, puts links where the administrator's commands will write. Nothing outside may change
  computer
  S=/var/lib/librewispr-server
  root 'cp /home/sam/librewispr-server . && ./librewispr-server install > /dev/null && echo precious > /etc/important && mkdir /etc/drop /root/mine'
  root 'librewispr-server backup mine/good.db'
  say "Every command, with links in the data folder"
  state > before.txt; wc -l < before.txt
  for links in .try "lock running certificates" "running restore.part sync.db.old sync.db-journal backups"; do
    echo "--- $links"
    for command in 'backup mine/b.db' 'backup -' invite accounts health 'check mine/good.db' 'remove 00' 'restore mine/good.db' install; do
      evil librewispr-server "cd $S; for f in $links; do rm -rf \$f; ln -sfn /etc/drop/\$f \$f; done; [ ! -L .try ] || ln -sfn /etc/important .try; [ ! -L backups ] || perl -e 'symlink(qq(/etc/drop/owned), qq(backup-\$_.part)) for 1..40000'"
      [ "$command" != 'restore mine/good.db' ] || root 'systemctl stop librewispr-server'
      root "librewispr-server $command > /tmp/out 2>&1; echo \"\$?  librewispr-server $command: \$(tr -cd '[:print:]' < /tmp/out | sed 's/^SQLite.*/a backup/' | head -c 90 | tr '\n' ' ')\""
      root 'systemctl reset-failed librewispr-server; systemctl start librewispr-server' 2> /dev/null || true
    done
    state > after.txt; diff before.txt after.txt || { echo "something outside has changed"; exit 1; }
    evil librewispr-server "cd $S; find . -type l -delete"
  done
  root 'ls -la mine; for f in mine/*; do librewispr-server check $f; done'
  say "A database that is a link to a secret"
  evil librewispr-server "cd $S && rm -f sync.db sync.db-wal sync.db-shm && ln -s /etc/shadow sync.db"
  for command in 'backup mine/d.db' accounts invite 'restore mine/good.db' 'backup -' health; do root "librewispr-server $command > /tmp/out 2>&1; echo \"  exit \$?\"; ! grep -q 'root:' /tmp/out" || { echo "the secret came out"; exit 1; }; done
  [ "$(root 'ls mine | tr "\n" " "')" = "b.db good.db " ]
  state > after.txt; diff before.txt after.txt
  say "A folder that is somebody else's link"
  evil sam 'cd /home/sam; ln -s /etc/drop data; mkdir own; ln -s /etc/drop own/deeper'
  for at in data own/deeper own/deeper/more; do if root "librewispr-server accounts --data=/home/sam/$at"; then exit 1; fi; if root "timeout 3 librewispr-server --listen 127.0.0.1:8001 --data=/home/sam/$at"; then exit 1; fi; done
  state > after.txt; diff before.txt after.txt
  say "What sam has tried before, with links in it"
  root "librewispr-server uninstall > /dev/null; rm -rf $S"; state > before.txt
  evil sam 'cd /home/sam; mkdir -p ~/.local/share/librewispr-server && cd ~/.local/share/librewispr-server && ln -s /etc/shadow sync.db && ln -s /etc/drop/lock lock && ln -s /etc/important .try && ln -s /etc/drop/running running'
  sam 'sudo ./librewispr-server install || true'; sam 'sudo rm -r ~/.local/share/librewispr-server; sudo ./librewispr-server install > /dev/null; sudo librewispr-server accounts'
  state > after.txt; diff before.txt after.txt
  [ "$(root 'cat /etc/important; ls /etc/drop | wc -l' | tr '\n' ' ')" = "precious 0 " ];;

voice)  # the same with the voice server, which may download nothing here
  docker build -q -t lwhost-voice "$here/voice" > /dev/null
  computer
  id=$(docker create lwhost-voice); docker cp -q "$id:/usr/local/bin/librewispr-voice" gotvoice; docker rm "$id" > /dev/null; docker image rm lwhost-voice > /dev/null
  chmod 755 gotvoice; docker cp -q gotvoice $box:/home/sam/librewispr-voice
  S=/var/lib/librewispr-voice
  say "As a service"
  root 'cp /home/sam/librewispr-voice . && ./librewispr-voice install --mirror http://127.0.0.1:1' | tee said.txt; grep -q "runs now" said.txt; grep -q "sotto:models?server=https%3A%2F%2F172" said.txt
  root 'mkdir /etc/drop && echo precious > /etc/important; librewispr-voice link; librewispr-voice health; ls -la /var/lib/librewispr-voice; ps -o user:20=,args= -C librewispr-voice'
  [ "$(root "find $S -not -user librewispr-voice | wc -l")" = 0 ]
  say "Every command, with links in the data folder"
  state > before.txt
  for links in .try "lock address joined" "key certificate.pem engines models"; do
    echo "--- $links"
    for command in link health install link; do
      evil librewispr-voice "cd $S; for f in $links; do rm -rf \$f; ln -sfn /etc/drop/\$f \$f; done; [ ! -L .try ] || ln -sfn /etc/important .try"
      root "librewispr-voice $command > /tmp/out 2>&1; echo \"\$?  librewispr-voice $command: \$(tr -cd '[:print:]' < /tmp/out | head -c 90)\""
      root 'systemctl reset-failed librewispr-voice; systemctl start librewispr-voice' 2> /dev/null || true
    done
    state > after.txt; diff before.txt after.txt || { echo "something outside has changed"; exit 1; }
    evil librewispr-voice "cd $S; find . -type l -delete"; root "systemctl restart librewispr-voice"; sleep 1
  done
  say "A key that is a link to a secret"
  evil librewispr-voice "cd $S; ln -sf /etc/shadow key"; root 'librewispr-voice link > /tmp/out 2>&1; cat /tmp/out; ! grep -q root: /tmp/out'
  evil librewispr-voice "cd $S; rm key"; root 'systemctl restart librewispr-voice; sleep 1; librewispr-voice link' | grep "sotto:models"
  state > after.txt; diff before.txt after.txt
  root 'librewispr-voice uninstall';;

arm)
  docker build -q --platform linux/arm64 --target file -o . "$here/server" > /dev/null; mv librewispr-server linux-arm64
  docker run --rm --name $box -v "$work:/w" -w /w debian:13-slim sh -euc 'apt-get update -qq; apt-get install -yqq --no-install-recommends qemu-user file > /dev/null 2>&1; file linux-arm64
    q=qemu-aarch64; export LIBREWISPR_DATA=/tmp/d; $q ./linux-arm64 > said & sleep 4; $q ./linux-arm64 health && echo answers; $q ./linux-arm64 invite; $q ./linux-arm64 backup b.db; $q ./linux-arm64 check b.db; rm b.db said' | tee out.txt
  grep -q "ARM aarch64.*statically linked" out.txt; grep -q "^answers" out.txt;;
esac
say "ok: $part"
