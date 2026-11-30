"""Local weather and webhook reference services. Python standard library only."""
import csv, json, os, time, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
BASE=Path(__file__).resolve().parents[1]
WEATHER=json.loads((BASE/'REFERENCE/weather_scenarios.json').read_text(encoding='utf-8'))
RECEIPTS=Path(__file__).resolve().parent/'receiver_receipts.jsonl'
class Handler(BaseHTTPRequestHandler):
 def respond(self,code,payload):
  b=json.dumps(payload).encode();self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  url=urllib.parse.urlsplit(self.path);q=urllib.parse.parse_qs(url.query)
  if url.path=='/health':return self.respond(200,{'ok':True,'service':self.server.mode})
  if self.server.mode=='receiver' and url.path=='/receipts':
   lines=[json.loads(x) for x in RECEIPTS.read_text().splitlines() if x.strip()] if RECEIPTS.exists() else []
   return self.respond(200,{'count':len(lines),'receipts':lines})
  if self.server.mode=='weather' and url.path=='/weather':
   if self.headers.get('X-API-Key')!=os.environ.get('WEATHER_API_KEY','local-weather-key'):return self.respond(401,{'error':'unauthorized'})
   if q.get('simulate')==['429']:return self.respond(429,{'error':'rate_limited'})
   if q.get('simulate')==['timeout']:time.sleep(3)
   try: lat=float(q['latitude'][0]);lon=float(q['longitude'][0])
   except (KeyError,ValueError,IndexError):return self.respond(400,{'error':'invalid_coordinates'})
   record=next((r for r in WEATHER if abs(r['latitude']-lat)<0.0001 and abs(r['longitude']-lon)<0.0001),None)
   return self.respond(200,record) if record else self.respond(404,{'error':'no_weather_match'})
  return self.respond(404,{'error':'not_found'})
 def do_POST(self):
  if self.server.mode!='receiver' or self.path!='/notify':return self.respond(404,{'error':'not_found'})
  if self.headers.get('X-Receiver-Token')!=os.environ.get('RECEIVER_TOKEN','local-receiver-token'):return self.respond(401,{'error':'unauthorized'})
  try:
   n=int(self.headers.get('Content-Length','0'))
   if n<=0 or n>100000:return self.respond(400,{'error':'invalid_body_size'})
   data=json.loads(self.rfile.read(n))
   expected={'event_id','transaction_id','order_id','amount','currency','transaction_status','location','weather','occurred_at'}
   if set(data)!=expected or set(data['location'])!={'city','latitude','longitude'} or set(data['weather'])!={'temperature_c','condition_code','description','observed_at'}:return self.respond(422,{'error':'invalid_notification_schema'})
   with RECEIPTS.open('a',encoding='utf-8') as f:f.write(json.dumps(data,ensure_ascii=False)+'\n')
   return self.respond(202,{'receipt_id':data['event_id'],'accepted':True})
  except (ValueError,TypeError,KeyError):return self.respond(400,{'error':'malformed_json'})
if __name__=='__main__':
 import argparse
 a=argparse.ArgumentParser();a.add_argument('mode',choices=['weather','receiver']);opts=a.parse_args()
 port=8766 if opts.mode=='weather' else 8767
 server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.mode=opts.mode
 print(f'{opts.mode} server on http://127.0.0.1:{port}',flush=True)
 server.serve_forever()
