# Local reference services

Python 3.9+; no pip packages. In two terminals run `python INPUT_FILES/LOCAL_SERVICES/reference_services.py weather` and `python INPUT_FILES/LOCAL_SERVICES/reference_services.py receiver` from the ZIP root. Both bind to localhost only. Check `http://127.0.0.1:8766/health` and `http://127.0.0.1:8767/health`.

For weather call `/weather?latitude=28.6139&longitude=77.209` with `X-API-Key: local-weather-key` unless you configure your own WEATHER_API_KEY. For notifications set `X-Receiver-Token: local-receiver-token` unless changed. Credentials are local defaults only, not real secrets. The receiver writes `receiver_receipts.jsonl` in its folder (ignored in Git). Remove the receipts file to reset local evidence. See API_CONTRACT.md for full request shapes.
