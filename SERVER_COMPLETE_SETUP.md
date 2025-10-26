# Complete Server Setup Guide - AI Trading Dashboard

Complete guide to set up the AI trading bot with dashboard on a fresh Ubuntu server from scratch.

**Server**: Ubuntu 20.04+
**Domain**: Your domain (e.g., `https://dashboard.yourdomain.com`)
**Final Result**: Multi-LLM trading bot with live dashboard

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Initial Server Setup](#initial-server-setup)
3. [Install System Dependencies](#install-system-dependencies)
4. [Install Miniconda](#install-miniconda)
5. [Setup Trading Bot](#setup-trading-bot)
6. [Configure Environment Variables](#configure-environment-variables)
7. [Setup Nginx & SSL](#setup-nginx--ssl)
8. [Start the Bot](#start-the-bot)
9. [Verify Everything Works](#verify-everything-works)
10. [Systemd Auto-Start (Optional)](#systemd-auto-start-optional)
11. [Troubleshooting](#troubleshooting)

---

## Prerequisites

- Ubuntu server (20.04 or newer)
- Root or sudo access
- Domain name with DNS access
- AsterDEX API keys and account IDs for 2 traders
- Telegram bot token and chat ID
- OpenRouter API key

---

## 1. Initial Server Setup

### Connect to Server

```bash
ssh root@YOUR_SERVER_IP
```

### Update System

```bash
apt update && apt upgrade -y
```

### Create Non-Root User (Optional but Recommended)

```bash
adduser trading
usermod -aG sudo trading
su - trading
```

For this guide, we'll use `root` for simplicity.

---

## 2. Install System Dependencies

```bash
# Essential build tools
apt install -y build-essential git curl wget

# Python development headers
apt install -y python3-dev python3-pip

# System libraries
apt install -y libssl-dev libffi-dev libxml2-dev libxslt1-dev zlib1g-dev

# Nginx and SSL tools
apt install -y nginx certbot python3-certbot-nginx

# Firewall
apt install -y ufw

# Screen (for process management)
apt install -y screen
```

### Configure Firewall

```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw status
```

---

## 3. Install Miniconda

### Download and Install

```bash
cd ~
wget https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
bash Miniconda3-latest-Linux-x86_64.sh -b -p ~/miniconda3
rm Miniconda3-latest-Linux-x86_64.sh
```

### Initialize Conda

```bash
~/miniconda3/bin/conda init bash
source ~/.bashrc
```

### Verify Installation

```bash
conda --version
# Should show: conda 24.x.x or similar
```

---

## 4. Setup Trading Bot

### Clone/Upload Project

**Option A: If using Git:**
```bash
cd ~
git clone https://github.com/yourusername/AI_Trading.git
cd AI_Trading
```

**Option B: If uploading manually:**
```bash
# On your local machine:
cd /path/to/your/AI_Trading
tar -czf ai_trading.tar.gz .
scp ai_trading.tar.gz root@YOUR_SERVER_IP:~/

# On server:
cd ~
mkdir -p AI_Trading
cd AI_Trading
tar -xzf ~/ai_trading.tar.gz
```

### Create Conda Environment

```bash
cd ~/AI_Trading

# Create environment with Python 3.12
conda create -n AI_TRADE python=3.12 -y

# Activate environment
conda activate AI_TRADE
```

### Install Python Dependencies

```bash
# Install the package in development mode
pip install -e .

# Install additional dependencies if needed
pip install psutil  # Required for dashboard
```

### Verify Installation

```bash
# Check bot command is available
which bot
# Should show: ~/miniconda3/envs/AI_TRADE/bin/bot

# Test bot command
bot --help
```

---

## 5. Configure Environment Variables

### Copy Example Environment File

```bash
cd ~/AI_Trading
cp .env.example .env
```

### Edit Configuration

```bash
nano .env
```

**Update these critical values:**

```bash
# === AsterDEX Configuration ===
ASTER__API_URL=https://fapi.asterdex.com
ASTER__API_KEY=your_asterdex_api_key_here
ASTER__API_SECRET=your_asterdex_api_secret_here
ASTER__ACCOUNT_ID=your_main_account_id

# === Telegram Notifications ===
NOTIFICATIONS__TELEGRAM_BOT_TOKEN=your_telegram_bot_token
NOTIFICATIONS__TELEGRAM_CHAT_ID=your_telegram_chat_id

# === Screening Configuration ===
SCREENING__SYMBOLS=BTC,ETH,SOL,XRP,ASTER,HYPE
SCREENING__MIN_VOLUME_USD=10000000  # $10M minimum
SCREENING__FUNDING_SCREEN_MIN=-0.001
SCREENING__FUNDING_SCREEN_MAX=0.001
SCREENING__ATR_PCT_MIN=0.005  # 0.5% minimum volatility

# === Risk Management ===
RISK__MAX_TRADE_RISK_PCT=1.5
RISK__LEVERAGE_CAP=5.0
RISK__MAX_OPEN_POSITIONS=2
RISK__DAILY_DRAWDOWN_HALT_PCT=5.0

# === LLM Configuration ===
LLM_1_API_KEY=your_openrouter_api_key_here
LLM_2_API_KEY=your_openrouter_api_key_here
PROMPTS__MIN_CONFIDENCE_TO_TRADE=60

# === Multi-LLM Configuration ===
MULTI_LLM__ENABLED=true
MULTI_LLM__COUNT=2

# Trader 1: Qwen
LLM_1_NAME=qwen-trader
LLM_1_MODEL=qwen/qwen-2.5-72b-instruct
LLM_1_PROVIDER=qwen
LLM_1_ASTER_API_KEY=trader1_asterdex_api_key
LLM_1_ASTER_API_SECRET=trader1_asterdex_api_secret
LLM_1_ASTER_ACCOUNT_ID=trader1_account_id

# Trader 2: DeepSeek
LLM_2_NAME=deepseek-trader
LLM_2_MODEL=deepseek/deepseek-v3.2-exp
LLM_2_PROVIDER=deepseek
LLM_2_ASTER_API_KEY=trader2_asterdex_api_key
LLM_2_ASTER_API_SECRET=trader2_asterdex_api_secret
LLM_2_ASTER_ACCOUNT_ID=trader2_account_id
```

**Save and exit:** `Ctrl+X`, then `Y`, then `Enter`

### Verify Configuration

```bash
# Test that bot can read config
bot check aster
```

---

## 6. Setup Nginx & SSL

### Configure DNS

Before proceeding, ensure your DNS is set up:

**On your domain registrar (GoDaddy, Namecheap, Cloudflare, etc.):**

```
Type: A
Name: dashboard (or @ for root domain)
Value: YOUR_SERVER_IP
TTL: 3600
```

**Verify DNS propagation:**
```bash
nslookup dashboard.yourdomain.com
# Should return: YOUR_SERVER_IP
```

### Create Nginx Configuration

```bash
# Create Nginx configuration for your domain
sudo nano /etc/nginx/sites-available/ai-trading-dashboard
```

**Add the following configuration (replace `dashboard.yourdomain.com` with your actual domain):**

```nginx
server {
    listen 80;
    server_name dashboard.yourdomain.com;

    # Root serves the dashboard directly
    location = / {
        proxy_pass http://localhost:8000/dashboard/multi-llm.html;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache_bypass $http_upgrade;
    }

    # Dashboard static files
    location /dashboard/ {
        proxy_pass http://localhost:8000/dashboard/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache_bypass $http_upgrade;
    }

    # API endpoints
    location /multi-llm/ {
        proxy_pass http://localhost:8000/multi-llm/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Security headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
}
```

**Save and exit:** `Ctrl+X`, then `Y`, then `Enter`

### Enable Configuration

```bash
# Remove default site
sudo rm -f /etc/nginx/sites-enabled/default

# Enable trading dashboard
sudo ln -s /etc/nginx/sites-available/ai-trading-dashboard /etc/nginx/sites-enabled/

# Test configuration
sudo nginx -t

# Restart Nginx
sudo systemctl restart nginx
sudo systemctl enable nginx
```

### Setup SSL Certificate

```bash
# Get free SSL certificate from Let's Encrypt (replace with your domain)
sudo certbot --nginx -d dashboard.yourdomain.com

# Follow the prompts:
# 1. Enter your email
# 2. Agree to terms of service
# 3. Choose to redirect HTTP to HTTPS (recommended: yes)
```

### Test SSL Auto-Renewal

```bash
sudo certbot renew --dry-run
```

---

## 7. Start the Bot

### Start Data Collector (Terminal 1)

```bash
cd ~/AI_Trading
conda activate AI_TRADE

# Start data collector in background
nohup bot collect-data > logs/data-collector.log 2>&1 &

# Save the process ID
echo $! > .pids/data-collector.pid
```

### Start Multi-LLM Bot (Terminal 2)

```bash
cd ~/AI_Trading
conda activate AI_TRADE

# Start multi-LLM trading bot
nohup bot multi-llm > logs/multi-llm.log 2>&1 &

# Save the process ID
echo $! > .pids/multi-llm.pid
```

### Start Dashboard (Terminal 3)

```bash
cd ~/AI_Trading
conda activate AI_TRADE

# Start dashboard on port 8000
nohup bot dashboard --port 8000 > logs/dashboard.log 2>&1 &

# Save the process ID
echo $! > .pids/dashboard.pid
```

### Verify All Services Started

```bash
# Check if all processes are running
ps aux | grep bot

# You should see 3+ processes:
# - bot collect-data
# - bot multi-llm (spawns qwen-trader and deepseek-trader)
# - bot dashboard
```

---

## 8. Verify Everything Works

### Check Running Processes

```bash
ps aux | grep bot
```

You should see 4+ processes:
- Data collector
- Multi-LLM manager
- qwen-trader
- deepseek-trader
- Dashboard

### Check Logs

```bash
# Data collector (should show candle data downloads)
tail -f logs/data-collector.log

# Multi-LLM bot (should show trading cycles)
tail -f logs/multi-llm.log

# Dashboard
tail -f logs/dashboard.log
```

Press `Ctrl+C` to stop tailing logs.

### Check Telegram Messages

```bash
# Should see telegram logs appearing
grep -E "telegram_message_sent|telegram_rate_limited" logs/multi-llm.log | tail -10
```

### Test Dashboard Locally

```bash
curl http://localhost:8000/dashboard/multi-llm.html
# Should return HTML content
```

### Test Dashboard via Domain

**Open in your browser:**
- Main URL: `https://dashboard.yourdomain.com/`
- Full URL: `https://dashboard.yourdomain.com/dashboard/multi-llm.html`

**You should see:**
- Combined performance metrics
- Individual trader cards (qwen-trader, deepseek-trader)
- Live positions
- Trade history
- Telegram messages feed
- "View Agent Logic & Prompts" buttons

---

## 9. Systemd Auto-Start (Optional)

To automatically start the bot when the server reboots:

### Create Start Script

```bash
cd ~/AI_Trading
nano start_all.sh
```

**Add the following content:**

```bash
#!/bin/bash
cd ~/AI_Trading
source ~/miniconda3/bin/activate AI_TRADE

# Create logs and pids directories
mkdir -p logs .pids

# Start data collector
nohup bot collect-data > logs/data-collector.log 2>&1 &
echo $! > .pids/data-collector.pid

# Wait a bit
sleep 5

# Start multi-LLM bot
nohup bot multi-llm > logs/multi-llm.log 2>&1 &
echo $! > .pids/multi-llm.pid

# Wait a bit
sleep 5

# Start dashboard
nohup bot dashboard --port 8000 > logs/dashboard.log 2>&1 &
echo $! > .pids/dashboard.pid

echo "All services started"
```

**Make it executable:**

```bash
chmod +x start_all.sh
```

### Create Stop Script

```bash
nano stop_all.sh
```

**Add the following content:**

```bash
#!/bin/bash
cd ~/AI_Trading

# Stop all services
if [ -f .pids/dashboard.pid ]; then
    kill $(cat .pids/dashboard.pid) 2>/dev/null
    rm .pids/dashboard.pid
fi

if [ -f .pids/multi-llm.pid ]; then
    kill $(cat .pids/multi-llm.pid) 2>/dev/null
    rm .pids/multi-llm.pid
fi

if [ -f .pids/data-collector.pid ]; then
    kill $(cat .pids/data-collector.pid) 2>/dev/null
    rm .pids/data-collector.pid
fi

# Kill any remaining bot processes
pkill -f "bot collect-data"
pkill -f "bot multi-llm"
pkill -f "bot dashboard"

echo "All services stopped"
```

**Make it executable:**

```bash
chmod +x stop_all.sh
```

### Create Systemd Service

```bash
sudo nano /etc/systemd/system/ai-trading.service
```

**Add the following content (update USERNAME and paths if needed):**

```ini
[Unit]
Description=AI Trading Multi-LLM Bot
After=network.target

[Service]
Type=forking
User=YOUR_USERNAME
WorkingDirectory=/home/YOUR_USERNAME/AI_Trading
ExecStart=/home/YOUR_USERNAME/AI_Trading/start_all.sh
ExecStop=/home/YOUR_USERNAME/AI_Trading/stop_all.sh
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

**Note:** If using root user, replace `/home/YOUR_USERNAME` with `/root`

### Enable and Start Service

```bash
# Reload systemd
sudo systemctl daemon-reload

# Enable auto-start on boot
sudo systemctl enable ai-trading

# Start the service
sudo systemctl start ai-trading

# Check status
sudo systemctl status ai-trading
```

### Service Management Commands

```bash
# Start
sudo systemctl start ai-trading

# Stop
sudo systemctl stop ai-trading

# Restart
sudo systemctl restart ai-trading

# View logs
sudo journalctl -u ai-trading -f
```

---

## 10. Monitoring & Maintenance

### Monitor Logs in Real-Time

```bash
# All logs
tail -f ~/AI_Trading/logs/*.log

# Just multi-LLM bot
tail -f ~/AI_Trading/logs/multi-llm.log

# Just data collector
tail -f ~/AI_Trading/logs/data-collector.log

# Nginx access logs
sudo tail -f /var/log/nginx/access.log

# Nginx error logs
sudo tail -f /var/log/nginx/error.log
```

### Check System Resources

```bash
# CPU and memory usage
htop

# Disk usage
df -h

# Process list
ps aux | grep bot
```

### Restart Bot

```bash
cd ~/AI_Trading
./stop_all.sh
./start_all.sh
```

### Update Configuration

```bash
# Edit .env
nano ~/AI_Trading/.env

# After changes, restart bot
cd ~/AI_Trading
./stop_all.sh
./start_all.sh
```

---

## 11. Troubleshooting

### Bot Won't Start

**Check conda environment:**
```bash
conda activate AI_TRADE
which bot
# Should show: ~/miniconda3/envs/AI_TRADE/bin/bot
```

**Check if bot is already running:**
```bash
ps aux | grep bot
# If running, stop it first
cd ~/AI_Trading
./stop_all.sh
```

**Check logs for errors:**
```bash
tail -50 logs/multi-llm.log
tail -50 logs/dashboard.log
tail -50 logs/data-collector.log
```

### Dashboard Shows "Failed to Load Data"

**Check if dashboard is running:**
```bash
ps aux | grep "bot dashboard"
curl http://localhost:8000/dashboard/multi-llm.html
```

**Check dashboard logs:**
```bash
tail -50 logs/dashboard.log
```

**Check if port 8000 is listening:**
```bash
netstat -tulpn | grep 8000
```

### Telegram Messages Not Showing

**Check logs exist:**
```bash
grep -E "telegram_message_sent|telegram_rate_limited" logs/multi-llm.log | tail -10
```

**If no results, check Telegram config:**
```bash
grep TELEGRAM .env
```

**Test Telegram manually:**
```bash
# Send test message
curl -X POST "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/sendMessage" \
  -d "chat_id=<YOUR_CHAT_ID>" \
  -d "text=Test from server"
```

### SSL Certificate Issues

**Check certificate status:**
```bash
certbot certificates
```

**Renew certificate manually:**
```bash
certbot renew
systemctl reload nginx
```

**Check Nginx logs:**
```bash
tail -50 /var/log/nginx/error.log
```

### Domain Not Resolving

**Check DNS:**
```bash
nslookup dashboard.yourdomain.com
dig dashboard.yourdomain.com
```

**Check Nginx config:**
```bash
sudo nginx -t
cat /etc/nginx/sites-enabled/ai-trading-dashboard
```

### Out of Memory

**Check memory usage:**
```bash
free -h
```

**If low on memory, add swap:**
```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### Processes Died

**Check PID files:**
```bash
cat .pids/*.pid
ps -p $(cat .pids/multi-llm.pid)
```

**Restart if needed:**
```bash
cd ~/AI_Trading
./stop_all.sh
./start_all.sh
```

---

## Quick Reference

### Important Directories

```
~/AI_Trading/                            # Main project directory
~/AI_Trading/logs/                       # Log files
~/AI_Trading/.pids/                      # Process ID files
~/AI_Trading/data/                       # Market data (parquet files)
/etc/nginx/sites-available/              # Nginx configs
/var/log/nginx/                          # Nginx logs
```

### Important Files

```
.env                                     # Configuration
start_all.sh                             # Start script
stop_all.sh                              # Stop script
logs/multi-llm.log                       # Main trading log
logs/dashboard.log                       # Dashboard log
logs/data-collector.log                  # Data collector log
```

### Common Commands

```bash
# Activate environment
conda activate AI_TRADE

# Start bot
cd ~/AI_Trading
./start_all.sh

# Stop bot
cd ~/AI_Trading
./stop_all.sh

# Check status
ps aux | grep bot

# View logs
tail -f ~/AI_Trading/logs/*.log

# Restart Nginx
sudo systemctl restart nginx

# Renew SSL
sudo certbot renew
```

### URLs

- Dashboard: `https://dashboard.yourdomain.com/`
- Full URL: `https://dashboard.yourdomain.com/dashboard/multi-llm.html`
- API: `https://dashboard.yourdomain.com/multi-llm/`

---

## Success Checklist

- [ ] Server updated and secured
- [ ] Firewall configured (ports 22, 80, 443)
- [ ] Miniconda installed
- [ ] AI_TRADE conda environment created
- [ ] Project files uploaded
- [ ] Python packages installed (`pip install -e .` and `pip install psutil`)
- [ ] `.env` file configured with API keys
- [ ] DNS pointing to server (dashboard.yourdomain.com → YOUR_SERVER_IP)
- [ ] Nginx installed and configured
- [ ] SSL certificate obtained and working
- [ ] Bot starts successfully (3 services: data collector, multi-llm, dashboard)
- [ ] Dashboard accessible at `https://dashboard.yourdomain.com/`
- [ ] Telegram messages appearing
- [ ] Both traders showing as "Running" in dashboard
- [ ] (Optional) Systemd service configured for auto-start

---

## Support

If you encounter issues not covered in troubleshooting:

1. Check logs first: `tail -50 logs/*.log`
2. Check Nginx logs: `tail -50 /var/log/nginx/error.log`
3. Verify all services running: `ps aux | grep bot`
4. Test API locally: `curl http://localhost:8000/multi-llm/comparison`
5. Check firewall: `ufw status`

---

**Last Updated**: 2025-01-26
**Version**: 1.0
