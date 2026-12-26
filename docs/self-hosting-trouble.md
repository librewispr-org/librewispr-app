# If something doesn't work

First look at what [the server](self-hosting.md) says: `docker logs librewispr`, or `journalctl -u librewispr-server` for the service. It never writes down who asked for what.

| What you see | What to do |
| --- | --- |
| LibreWispr can't reach the server | Open its address in a browser. It should say "The LibreWispr server is running". If it doesn't, a firewall may be in the way. With `ufw`: `sudo ufw allow 8000/tcp` |
| "No certificate … yet" | The name has to point to this computer, and ports 80 and 443 have to be reachable from the internet. Try `curl -I http://sync.example.com` from another network, such as your phone's. The server tries again by itself |
| "Another program already uses port 443" | Let that program pass the name on, and start the server with [`--url`](self-hosting-https.md#behind-a-proxy) |
| "Another program already uses :8000" | Choose another port: `--listen :8123` |
| "Ports 80 and 443 need the administrator's rights" | Put `sudo` in front, or use `install` |
| "This computer is on the internet" | A server with a public address needs HTTPS. Start it with [`--domain`](self-hosting-https.md#with-a-domain-name) |
| "Can't write to …" | The data folder belongs to another user. It has to belong to the one that runs the server, or to root with Docker |
| "didn't accept this device's signature" | The proxy doesn't pass on the host name, or the server doesn't know the name that this device uses. Its log says which. [Both are explained here](self-hosting-https.md#behind-a-proxy) |
| The log says "A device was turned away" | If the name in that line is yours, [add it](self-hosting-https.md#behind-a-proxy). If not, a device has logged in to a server of somebody else, who tried to get in here with that |
| "Use an address that starts with https://" | LibreWispr accepts `http://` only for private addresses, such as `http://192.168.1.5:8000` |
| "Permission denied" from Docker | Put `sudo` in front, or add yourself to the group: `sudo usermod -aG docker $USER`, then log out and in again |
| `install` says that there is no systemd | Let your system start `librewispr-server` as it starts other programs |
| The link was lost, or is too old | [Make another one](self-hosting-upkeep.md#more-people) |

To see each request with its outcome, start the server with `--log-requests`.

[Report a problem](https://github.com/librewispr-org/librewispr-app/issues)
