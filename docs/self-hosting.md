# Your own server

The server keeps LibreWispr [the same on all your devices](sync.md). It only passes on sealed data, which it can't read.

1. Start it with Docker, Docker Compose or as a single file.
2. Copy the link that it prints.
3. Paste the link into LibreWispr, under **Settings > Devices > Set up**.

## What you need

- **A computer that stays on:** a home server, a Raspberry Pi with a 64-bit system, an LXC container or a rented server. The server uses about 30 MB of memory, and more for a moment while a lot is sent.
- **A domain name, if you want to sync from everywhere.** It has to point to the server, and ports 80 and 443 have to be open. The server then gets its own certificate for HTTPS. At home, or with [Tailscale](self-hosting-https.md#with-tailscale), you don't need one.

## Docker

At home:

```sh
docker run -d --name librewispr --restart unless-stopped --network host -v librewispr:/data ghcr.io/librewispr-org/librewispr-server
```

With a domain name:

```sh
docker run -d --name librewispr --restart unless-stopped -p 80:80 -p 443:443 -v librewispr:/data ghcr.io/librewispr-org/librewispr-server --domain sync.example.com
```

This shows the link:

```sh
docker logs librewispr
```

## Docker Compose

Save this as `compose.yaml`, with your own name in it:

```yaml
services:
  librewispr:
    image: ghcr.io/librewispr-org/librewispr-server
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    environment:
      LIBREWISPR_DOMAIN: sync.example.com
    volumes: ["./data:/data"]
```

```sh
docker compose up -d
docker compose logs
```

At home, without a domain name, write `network_mode: host` in place of `ports` and `environment`.

## A single file

It runs on every GNU/Linux system, also in an LXC container, and needs nothing else.

```sh
wget -O librewispr-server https://github.com/librewispr-org/librewispr-app/releases/latest/download/librewispr-server-linux-x64
chmod +x librewispr-server
./librewispr-server
```

On a Raspberry Pi and other ARM computers, the file is called `librewispr-server-linux-arm64`.

To let it start with the computer:

```sh
sudo ./librewispr-server install
```

With a domain name:

```sh
sudo ./librewispr-server install --domain sync.example.com
```

## Connect LibreWispr

The server prints a link that begins with `sotto:setup`. It works once, for seven days.

1. In LibreWispr, open **Settings**, find **Devices** and choose **Set up**. Paste the link.
2. Write down the 12 words that appear. They are the only way back if you lose all your devices.
3. Choose **Connect another device** for each of the others.

Now set up [backups](self-hosting-upkeep.md#backups).

## What the server knows

It stores sealed envelopes, public keys and counters. It can see how many devices you have, when they sync, and how much. It can't see your words, your dictations, or the names of your devices. [The full list](sync-protocol.md#what-each-party-can-and-cant-do)

The design is new, and nobody outside the project has audited it yet.

## More

- [HTTPS, Tailscale and proxies](self-hosting-https.md)
- [Backups, updates and more people](self-hosting-upkeep.md)
- [If something doesn't work](self-hosting-trouble.md)
