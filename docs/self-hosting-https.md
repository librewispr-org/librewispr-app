# HTTPS, Tailscale and proxies

How your devices reach [your server](self-hosting.md).

| Where you sync | What to do |
| --- | --- |
| Only at home | Nothing. An address such as `http://192.168.1.5:8000` is enough |
| Everywhere, without opening anything to the internet | [Tailscale](#with-tailscale) |
| Everywhere, with a domain name | [`--domain`](#with-a-domain-name) |
| nginx, Caddy, Traefik or a NAS already uses ports 80 and 443 | [`--url`](#behind-a-proxy) |

What you say is sealed on your device in every case. Without HTTPS, somebody in the same network could see when you sync, but not what. If they mean harm, they could also delete your account on the server, or make your 12 words useless. Your devices keep everything. LibreWispr accepts addresses without HTTPS only inside of private networks.

## With Tailscale

[Tailscale](https://tailscale.com) connects your devices as if they were in one room, and encrypts what goes between them. Install it on the server and on your devices, and start the server with its Tailscale address. `tailscale ip -4` shows it.

```sh
./librewispr-server --url http://100.101.102.103:8000
```

The same setting works with `install` and at the end of the `docker run` command.

## With a domain name

1. Where you bought the domain, add an `A` record for a name such as `sync.example.com`, with the public address of your server.
2. Let ports 80 and 443 reach it. A rented server may have a firewall. At home, the router has to pass them on.
3. Start the server with `--domain sync.example.com`.

The server gets a certificate from [Let's Encrypt](https://letsencrypt.org) and renews it. By using `--domain`, you accept [their terms](https://letsencrypt.org/repository/).

- **No domain name?** Services such as [DuckDNS](https://www.duckdns.org) give you one for free, for example `my-name.duckdns.org`.
- **The name appears in a public list,** as for every website with a certificate. Choose one that says nothing about you.
- **Your provider may not give you an address of your own.** Then nothing from outside can reach you. Use Tailscale.
- **Your own certificate authority** works if it speaks ACME. Set `LIBREWISPR_ACME_DIRECTORY` to its address, and `LIBREWISPR_ACME_CA` to a file with its root certificate.

## Behind a proxy

Start the server with the address that your devices use. It then listens on port 8000, and the proxy takes care of HTTPS.

```sh
docker run -d --name librewispr --restart unless-stopped -p 127.0.0.1:8000:8000 -v librewispr:/data ghcr.io/librewispr-org/librewispr-server --url https://sync.example.com
```

With the single file, `--listen 127.0.0.1:8000` lets only programs on the same computer reach it.

The proxy has to pass on the host name, or nobody can log in: each device signs which server it is talking to. It also has to set `X-Forwarded-For`, because limits count for each visitor. Without it, all visitors together count as one.

**If your devices use more than one address,** write all of them, with commas between them. The first one is used in links. The server doesn't accept logins for a name that it doesn't know.

```sh
./librewispr-server --url https://sync.example.com,http://192.168.1.5:8000
```

**Caddy**

```
sync.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

**nginx**

```nginx
server {
    listen 443 ssl;
    server_name sync.example.com;
    ssl_certificate     /etc/letsencrypt/live/sync.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/sync.example.com/privkey.pem;
    access_log off;
    client_max_body_size 40m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

**Traefik**, in `compose.yaml`. The network, the entry point and the resolver have the names from your own setup.

```yaml
services:
  librewispr:
    image: ghcr.io/librewispr-org/librewispr-server
    restart: unless-stopped
    environment:
      LIBREWISPR_URL: https://sync.example.com
    volumes: ["./data:/data"]
    networks: [traefik]
    labels:
      traefik.enable: true
      traefik.http.routers.librewispr.rule: Host(`sync.example.com`)
      traefik.http.routers.librewispr.entrypoints: websecure
      traefik.http.routers.librewispr.tls.certresolver: letsencrypt
      traefik.http.services.librewispr.loadbalancer.server.port: 8000
networks:
  traefik:
    external: true
```

**A NAS** has a proxy of its own. Make a rule from HTTPS, your name, port 443, to HTTP, `localhost`, port 8000. The project hasn't tried this on a NAS itself.

- **Synology:** Control Panel > Login Portal > Advanced > Reverse Proxy.
- **QNAP:** Control Panel > Network & File Services > Network Access > Reverse Proxy.
