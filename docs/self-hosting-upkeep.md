# Backups, updates and more people

For [your own server](self-hosting.md). The commands are for Docker. The others are:

| Set up with | Write this in place of `docker exec librewispr librewispr-server` |
| --- | --- |
| Docker Compose | `docker compose exec librewispr librewispr-server` |
| The single file, as a service | `sudo librewispr-server` |
| The single file | `./librewispr-server` |

## Backups

```sh
docker exec librewispr librewispr-server backup - > librewispr.db
```

This works while the server runs. The file is as sealed as the server itself. Each of your devices also has a full copy of everything, so a broken server isn't the end.

Every night, with one file for each day of the week: run `crontab -e` and add this line.

```
0 4 * * * mkdir -p ~/librewispr && docker exec librewispr librewispr-server backup - > ~/librewispr/new && mv ~/librewispr/new ~/librewispr/$(date +\%a).db
```

Copy that folder to another computer now and then.

**Is a backup any good?** This changes nothing:

```sh
docker exec -i librewispr librewispr-server check - < librewispr.db
```

**Restore one:**

```sh
docker stop librewispr
docker run --rm -i --volumes-from librewispr ghcr.io/librewispr-org/librewispr-server restore - < librewispr.db
docker start librewispr
```

With the service, it is `sudo systemctl stop librewispr-server`, then `sudo librewispr-server restore librewispr.db`, then `sudo systemctl start librewispr-server`.

Then open LibreWispr on the device that you used last. Your devices put back what the backup doesn't have, and say so. A device that you removed after the backup was made can log in again until one of yours has synced. It can't read anything new.

## Updates

**Docker:** remove the container and start it again with [the same command](self-hosting.md#docker). The data stays in the volume.

```sh
docker pull ghcr.io/librewispr-org/librewispr-server
docker rm -f librewispr
```

**Docker Compose:**

```sh
docker compose pull
docker compose up -d
```

**The single file:** download it again, then run `sudo ./librewispr-server install`. It keeps its settings and its data.

## More people

Everybody has an account of their own. You can't read theirs, and they can't see yours. Each person needs an invitation, which works once:

```sh
docker exec librewispr librewispr-server invite
```

This lists the accounts by number. The server knows no names.

```sh
docker exec librewispr librewispr-server accounts
```

To delete an account with everything in it, write its number after `remove`:

```sh
docker exec librewispr librewispr-server remove NUMBER
```

## A lost phone or laptop

There is nothing to do on the server. Remove the device in LibreWispr, on another one of yours. [What to do](sync.md#a-device-is-lost-or-stolen)

## Move to another computer

1. Make a backup on the old computer, and stop the server there.
2. Start the server on the new computer, and restore the backup.
3. If the name stays the same, let it point to the new computer. Otherwise, enter the new address on each device under **Settings > Devices > More**.

## Settings

`librewispr-server help` lists all commands and settings. With Docker, write a setting at the end of the `docker run` command, or give it as an environment variable.

| Setting | Variable | |
| --- | --- | --- |
| `--domain` | `LIBREWISPR_DOMAIN` | The name to get a certificate for |
| `--url` | `LIBREWISPR_URL` | The address that devices use, if something else takes care of HTTPS |
| `--listen` | `LIBREWISPR_LISTEN` | Another port, such as `:8123`. Normally `:8000` |
| `--data` | `LIBREWISPR_DATA` | Another folder for the data |
| `--account-mb` | `LIBREWISPR_ACCOUNT_MB` | The most that one account may store. Normally 500, which is years of dictating. The list of devices and the list of contents come on top. They can't take more than about 50 MB, and usually take less than one. An account that is full can still remove a lost device |

The data is in the volume `librewispr` or the folder `data` with Docker, in `/var/lib/librewispr-server` as a service, and in `~/.local/share/librewispr-server` if you run the file yourself.

**Fewer rights for the container.** It gives up all of its rights by itself, right after it has started. To not give it any from the beginning, add `--user 10001:10001 --cap-drop ALL --read-only --security-opt no-new-privileges`. A folder in place of the volume then has to belong to user 10001.

## Take it away

- **Docker:** `docker rm -f librewispr`. To delete the data as well: `docker volume rm librewispr`.
- **The service:** `sudo librewispr-server uninstall`. It says where the data is.

LibreWispr goes on without synchronization on each of your devices.

## Build it yourself

The server is a small program in Go, under the AGPL. [How to build it](../server/README.md#building-it), and how to check that the released file was made from this source.
