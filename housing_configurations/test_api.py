"""Exercise the new endpoint on an ephemeral local port; no browser/map is opened."""
import http.client, json, threading, unittest
from pathlib import Path
from unittest.mock import patch
from server import H, Server

class QuietHandler(H):
    def log_message(self,*args):pass

class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=Server(('127.0.0.1',0),QuietHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(timeout=2)
    def post(self,body):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        try:
            c.request('POST','/api/configuration-search',body=body,headers={'Content-Type':'application/json'})
            r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def test_live_catalog_query(self):
        status,result=self.post(json.dumps({'members':[{'id':'solo','privacy':'private'}, {'id':'a','privacy':'shared'},{'id':'b','privacy':'shared'}],
            'period':'month','bedrooms':2,'bathrooms':2,'includePossible':True,'limit':2}))
        self.assertEqual(status,200);self.assertGreater(result['matchedConfigurations'],0)
        self.assertLessEqual(result['returned'],2);self.assertEqual(result['moneyUnit'],'USD cents')
        for x in result['results']:
            self.assertEqual(x['groupSize'] if 'groupSize' in x else len(x['members']),3)
            self.assertEqual(x['bathrooms'],2)
            self.assertEqual(sum(v['rentLowCents'] for v in x['members']),x['rent']['fullRentLowCents'])
    def test_bad_json_and_bad_request(self):
        self.assertEqual(self.post('{bad')[0],400)
        self.assertEqual(self.post(json.dumps({'members':[],'period':'month'}))[0],400)
    def test_missing_dataset_is_actionable(self):
        with patch('housing_configurations.api.PATH',Path('/nonexistent-configuration-dataset.json')):
            self.assertEqual(self.post(json.dumps({'members':[{'id':'a'}],'period':'month'}))[0],503)

if __name__=='__main__':unittest.main()
