# Run the app on Oracle Cloud, for one person

The app runs on the server all the time, so scheduled posts go out while your computer is off. You open it through SSH, a
private encrypted connection. Nobody else can reach it, so it needs no web address, HTTPS or Google sign-in.

**Never open port 3000 on the server.** Sign-in has no password in this setup. To share the app with other people, follow
"Before you put this online" in the README first.

In the commands, replace `KEY` with the path of your key file and `SERVER_IP` with the public IP address.

## 1. Create the server

In the Oracle Cloud Console, open **Compute > Instances > Create instance**:

| Setting | Choose |
|---|---|
| Image | Canonical Ubuntu 24.04 |
| Shape | Ampere, `VM.Standard.A1.Flex`, with **1 OCPU and 6 GB** |
| Network | Create a new network if you have none, and assign a public IPv4 address |
| SSH keys | Generate a key pair, then **Save private key** |

Check that it says **Always Free eligible** before you create it. Leave the network rules as they are: only SSH (port 22) is
needed. Keep the key file private. Without it you cannot get into the server.

"Out of host capacity" means no free servers are left right now. Try again later.

## 2. Prepare the server

On your computer, connect:

```bash
ssh -i KEY ubuntu@SERVER_IP
```

Then, on the server:

```bash
sudo apt update && sudo apt install -y docker.io docker-buildx docker-compose-v2 && sudo usermod -aG docker ubuntu
```

```bash
git clone https://github.com/ArunKumar071106/Social-Media-Agent-AI.git
```

```bash
exit
```

## 3. Copy your data and settings

On your computer, in the project folder, with the app running. Stop the parts that write data:

```bash
docker compose stop web api worker beat
```

```bash
docker compose exec postgres pg_dump -U smm -Fc -f /tmp/app.dump smm
```

```bash
docker compose cp postgres:/tmp/app.dump app.dump
```

```bash
docker run --rm -v social-media-agent-ai_media:/data -v "${PWD}:/out" postgres:16 tar --xattrs --xattrs-include='*' -C /data -czf /out/media.tar.gz .
```

```bash
scp -i KEY .env app.dump media.tar.gz ubuntu@SERVER_IP:Social-Media-Agent-AI/
```

Then stop the app on your computer, and **leave it stopped**. Two running copies would both publish your scheduled posts.

```bash
docker compose stop
```

## 4. Start the app on the server

Connect again as in step 2, then:

```bash
cd Social-Media-Agent-AI && chmod 600 .env && printf '\nCOMPOSE_FILE=docker-compose.yml:docker-compose.server.yml\n' >> .env
```

```bash
docker compose up -d --wait postgres
```

```bash
docker compose cp app.dump postgres:/tmp/app.dump && docker compose exec postgres pg_restore -U smm -d smm --single-transaction /tmp/app.dump
```

```bash
docker volume create social-media-agent-ai_media && docker run --rm -v social-media-agent-ai_media:/data -v "${PWD}:/in" postgres:16 tar --xattrs --xattrs-include='*' -C /data -xzf /in/media.tar.gz
```

```bash
docker compose up --build -d
```

A warning that the media volume already exists is fine. The first start takes several minutes. When it works, delete `app.dump` and `media.tar.gz` on both computers, or keep one
copy somewhere private as a backup.

## 5. Open the app

On your computer, run this and leave the window open:

```bash
ssh -i KEY -N -L 3000:localhost:3000 ubuntu@SERVER_IP
```

Open http://localhost:3000. It shows nothing in the window while it works. Close the window to disconnect; the app keeps
running on the server.

## Good to know

- **Update:** on the server, in the project folder, run `git pull` and then `docker compose up --build -d`.
- **Back up:** run the `pg_dump`, `cp` and `tar` commands from step 3 on the server, then copy the files to your computer with
  `scp`. Do this every week. Oracle can take back a free server that is mostly idle for 7 days.
- **Limits:** going over Oracle's free limits can disable your servers. Keep to this one server.
