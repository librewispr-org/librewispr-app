# Your own voice server

**It can't be downloaded yet.** It comes with a later version of LibreWispr, and so does the field for its link. Until then, the commands below find nothing, and [`librewispr serve`](serve.md) does much the same on a computer where LibreWispr runs.

A computer with a strong graphics card can do the work for all your others: speech, clean-up and written notes. Your laptop sends it the sound and gets the text back. Nothing leaves your network.

This is for a computer without a window, such as a server or a machine for local AI. If LibreWispr itself runs on the strong computer, [`librewispr serve`](serve.md) does the same.

## Quick start

### 1. Start it

**With Docker**

```sh
docker run -d --name librewispr-voice --restart unless-stopped --gpus all --network host -v librewispr-voice:/data ghcr.io/librewispr-org/librewispr-voice
docker logs -f librewispr-voice
```

For an AMD or Intel card, write `--device /dev/dri` in the place of `--gpus all`. Without a card, leave it out.

**Or as one file**, on 64-bit GNU/Linux

```sh
curl -fLo librewispr-voice https://github.com/librewispr-org/librewispr-app/releases/latest/download/librewispr-voice-linux-x64
chmod +x librewispr-voice
./librewispr-voice
```

`sudo ./librewispr-voice install` makes it a service that starts with the computer.

### 2. Wait for the link

It finds the graphics card, picks the models that suit it, and downloads them: 1 to 16 GB. Then it prints a link.

### 3. Paste the link

In LibreWispr on your other computer, open **Models**, choose **My own server**, paste the link and press **Connect**. That sets up everything.

`librewispr-voice link` prints the link again for the next device. In Docker: `docker exec librewispr-voice librewispr-voice link`

## Which models it picks

| Memory of the card | Speech | Clean-up | Notes and editing by voice | Download |
| --- | --- | --- | --- | --- |
| **24 GB**, such as an RTX 4090 or 3090 | Cohere Transcribe 2.0, full precision | Text Edit 2B | Qwen 3.5 9B | 16 GB |
| **10 GB**, such as an RTX 3080 | Cohere Transcribe 2.0, full precision | Text Edit 2B | | 5.5 GB |
| **6 GB**, or a chip inside a recent processor | Cohere Transcribe 2.0 | Text Edit 2B | | 3.5 GB |
| **Less, or no card** | Cohere Transcribe 2.0 Nano | Text Edit 0.8B | | 1 GB |

**Why isn't the speech model for a large card larger?** Because no larger one hears better. Of all speech models that anybody can download, Cohere Transcribe 2.0 makes the fewest mistakes in English, with 2 billion parameters:

| Model | Parameters | Word errors\* |
| --- | --- | --- |
| **Cohere Transcribe 2.0** | 2 billion | **5.0%** |
| Cohere Transcribe 2.0 Nano | 0.45 billion | 5.8% |
| Nemotron 3.5 Transcribe | 30 billion | 6.1% |
| Voxtral Small | 24 billion | 7.4% |
| Whisper large-v3 | 1.5 billion | 8.2% |

\* The average of nine English test sets of the [Open ASR Leaderboard](https://huggingface.co/spaces/hf-audio/open_asr_leaderboard) on 4 December 2026, as listed on [Cohere's page](https://huggingface.co/CohereLabs/cohere-transcribe-2.0). On its 14 languages it's also ahead of these, except in a few single languages.

What a large card gives you is speed, and room for a model that writes. All models in the first table are under free licenses: Apache 2.0, and AGPL for Text Edit.

**You want another model?** `--speech`, `--cleanup` and `--writer` take a name from `librewispr-voice models`, or a file of your own that [llama.cpp](https://github.com/ggml-org/llama.cpp) can run, such as `--writer /models/my-model.gguf`. A speech model has a second file that begins with `mmproj-`. Put it next to the first.

## Good to know

- **Away from home,** or while the server is off, LibreWispr uses the model on your own computer. So keep one there. With [Tailscale](https://tailscale.com) on both computers, the server also works from outside. It prints a second link for that.
- **Languages:** Arabic, Chinese, Dutch, English, French, German, Greek, Italian, Japanese, Korean, Polish, Portuguese, Spanish and Vietnamese. If you've chosen another one in LibreWispr, your own computer listens.
- **Several people** can use one server. They are served one after the other.
- **NVIDIA cards** need a driver from version 525 on. In Docker they also need the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Without Docker, the system has to be Ubuntu 24.04, Debian 13, Fedora 39 or newer.
- **On Windows,** use Docker Desktop, and write `-p 8645:8645` in the place of `--network host`. Put the address of the computer into the link where it says `ADDRESS`.
- **What has been tried:** AMD graphics and processors, with and without Docker. We have no NVIDIA card. If you have one, please [tell us how it went](https://github.com/librewispr-org/librewispr-app/issues).

## Is it private?

- The server keeps nothing of what is said, neither the sound nor the text, and writes no log about who asked.
- The connection is encrypted. The server makes its own certificate, and the link contains its fingerprint. LibreWispr sends nothing to a server that can't show exactly this certificate.
- Everybody needs the key, which is in the link. So treat the link like a password.
- Don't open its port to the internet. Use Tailscale or WireGuard, or a web server with HTTPS in front, and start the server with `--url https://voice.example.com`.

## With other programs

Anything that has a field for an "OpenAI-compatible" address can use it, such as Home Assistant or Open WebUI: `http://192.168.1.20:8645/v1`, with the key from the link. Most programs don't accept the server's own certificate, so this is the address with `http`. Then others in your network could listen in.

```sh
curl http://192.168.1.20:8645/v1/audio/transcriptions -H "Authorization: Bearer KEY" -F file=@meeting.wav
```

It reads recordings of nearly any kind, up to four hours at a time. Without Docker, that needs `ffmpeg` on the server. Otherwise it reads WAV, and MP3 and FLAC up to half a minute.

## Update and remove

| | Docker | One file |
| --- | --- | --- |
| **Update** | `docker pull ghcr.io/librewispr-org/librewispr-voice`, then `docker rm -f librewispr-voice` and the first command again | Download it again, then `sudo ./librewispr-voice install` |
| **Remove** | `docker rm -f librewispr-voice`, and `docker volume rm librewispr-voice` for the models | `sudo librewispr-voice uninstall`. It says where the models are |

The models and the link stay the same after an update.

## If it doesn't work

| | |
| --- | --- |
| What does it say? | `docker logs librewispr-voice`, or `journalctl -u librewispr-voice` for the service |
| "CUDA can't be used" | It says why behind that. The next best engine takes over by itself |
| "Can't reach the voice server" | Both computers have to be in the same network, and the firewall of the server has to let port 8645 through |
| "This isn't the server that the link is from" | It was set up anew, or another computer has its address now. Use its new link |
| Another program needs the card's memory | Start it with fewer or smaller models, for example `--size 6` or `--writer none` |

`librewispr-voice help` lists all settings. The source is in [`voice/`](../voice), under the AGPL.
