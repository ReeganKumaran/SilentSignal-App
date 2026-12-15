PY := .venv/bin/python
PI_HOST ?= benx.local
PI_USER ?= benx
PI_DIR ?= /home/$(PI_USER)/silentsignal-pi
LAPTOP_IP ?= $(shell ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | cut -d' ' -f1)
LAPTOP_URL ?= http://$(LAPTOP_IP):8000

.PHONY: demo-bed04 setup assets run sim train test web web-build pi-deploy pi-url pi-logs pi-fake share share-draft tg-login tg-chats tg-logout rppg-check

ASSETS := data/assets
MP := https://storage.googleapis.com/mediapipe-models

setup: assets
	uv venv --python 3.11 .venv
	uv pip install --python $(PY) -r requirements.txt
	cd web && npm install && npm run build

# official MediaPipe models + YAMNet class map (git-ignored, ~14 MB)
assets: $(ASSETS)/face_landmarker.task $(ASSETS)/pose_landmarker_lite.task $(ASSETS)/yamnet.tflite $(ASSETS)/yamnet_class_map.csv

$(ASSETS)/face_landmarker.task:
	mkdir -p $(ASSETS) && curl -sSfL -o $@ $(MP)/face_landmarker/face_landmarker/float16/1/face_landmarker.task
$(ASSETS)/pose_landmarker_lite.task:
	mkdir -p $(ASSETS) && curl -sSfL -o $@ $(MP)/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task
$(ASSETS)/yamnet.tflite:
	mkdir -p $(ASSETS) && curl -sSfL -o $@ $(MP)/audio_classifier/yamnet/float32/1/yamnet.tflite
$(ASSETS)/yamnet_class_map.csv:
	mkdir -p $(ASSETS) && curl -sSfL -o $@ https://raw.githubusercontent.com/tensorflow/models/master/research/audioset/yamnet/yamnet_class_map.csv

web/dist/index.html:
	cd web && npm install && npm run build

run: web/dist/index.html
	$(PY) -m silentsignal.server.app

sim: web/dist/index.html
	SIMULATE=1 MOCK_APIS=1 $(PY) -m silentsignal.server.app

# the fixed judging replay: alert, voices, bedside check, sensor dropout (fresh database each run)
PORT ?= 8000
demo-bed04: web/dist/index.html
	$(PY) -m prepare_bed04_demo
	test -f data/models/synthetic-demo.joblib || $(PY) -m train_synthetic_demo
	SIMULATE=1 MOCK_APIS=1 LIVE_BED=04 SERVER_HOST=127.0.0.1 SERVER_PORT=$(PORT) ALERT_SUSTAIN_S=15 STRONG_PAIN_SUSTAIN_S=5 \
	  SIM_SESSION=data/demo/bed04.jsonl SIM_SESSION_LOOP=0 SYNTHETIC_MODEL_PATH=data/models/synthetic-demo.joblib \
	  SILENTSIGNAL_DB_PATH=data/demo/replay-$$(date +%s).db $(PY) -m silentsignal.server.app

train:
	$(PY) -m training.build_dataset
	$(PY) -m training.train
	$(PY) -m training.evaluate

test:
	$(PY) -m pytest -q

web:
	cd web && npm run dev

web-build:
	cd web && npm run build

# test the bedside agent on this laptop with a synthetic pulse (server must be running)
# point an already-installed Pi at this laptop's current IP (after changing Wi-Fi) and restart it
pi-url:
	ssh $(PI_USER)@$(PI_HOST) 'cd $(PI_DIR) && (grep -v "^LAPTOP_URL=" .env || true) > .env.tmp && echo "LAPTOP_URL=$(LAPTOP_URL)" >> .env.tmp && mv .env.tmp .env && sudo systemctl restart silentsignal-pi && echo "Pi now posts to $(LAPTOP_URL)"'

# follow the Pi agent's log
pi-logs:
	ssh $(PI_USER)@$(PI_HOST) 'journalctl -u silentsignal-pi -f -n 30'

pi-fake:
	cd pi && LAPTOP_URL=http://localhost:8000 ../$(PY) agent.py --fake --no-oled --no-buzzer

pi-deploy:
	@test -n "$(LAPTOP_IP)" || (echo "no laptop IP found: pass LAPTOP_URL=http://<laptop-ip>:8000"; exit 1)
	@echo "deploying to $(PI_USER)@$(PI_HOST); the Pi will post to $(LAPTOP_URL)"
	rsync -av --exclude __pycache__ --exclude .venv --exclude .env pi/ $(PI_USER)@$(PI_HOST):$(PI_DIR)/
	ssh $(PI_USER)@$(PI_HOST) 'set -e; cd $(PI_DIR); \
	  sudo apt-get install -y python3-venv python3-numpy python3-scipy python3-lgpio i2c-tools; \
	  python3 -m venv --system-site-packages .venv; .venv/bin/pip install -r requirements.txt; \
	  test -f .env || printf "BED=04\n" > .env; \
	  grep -v "^LAPTOP_URL=" .env > .env.tmp || true; echo "LAPTOP_URL=$(LAPTOP_URL)" >> .env.tmp; mv .env.tmp .env; \
	  sed "s#User=pi#User=$(PI_USER)#; s#/home/pi/silentsignal-pi#$(PI_DIR)#g" silentsignal-pi.service | sudo tee /etc/systemd/system/silentsignal-pi.service >/dev/null; \
	  sudo systemctl daemon-reload; sudo systemctl enable silentsignal-pi; sudo systemctl restart silentsignal-pi; \
	  systemctl --no-pager status silentsignal-pi | head -5'

# post "what changed + screenshots" to the dev Telegram group:  make share NOTE="what and why"
share:
	$(PY) devtools/share_update.py --note "$(NOTE)" $(SHARE_ARGS)

share-draft:
	$(PY) devtools/share_update.py --draft --note "$(NOTE)" $(SHARE_ARGS)

# post dev updates as your own Telegram account (when you can't create a bot)
tg-login:
	$(PY) devtools/telegram_user.py login

tg-chats:
	$(PY) devtools/telegram_user.py chats

tg-logout:
	$(PY) devtools/telegram_user.py logout

# compare the experimental camera heart rate with the Pi finger sensor (server stopped, Pi agent running)
MINUTES ?= 3
rppg-check:
	$(PY) devtools/validate_rppg.py --minutes $(MINUTES)
