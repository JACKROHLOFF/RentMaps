"""Read a request JSON file (or stdin) and print backend configuration matches."""
import argparse, json, pathlib, sys
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from housing_configurations.search import search_catalog

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('request',help='Path to request JSON, or - for stdin')
    args=parser.parse_args()
    try:
        query=json.load(sys.stdin) if args.request=='-' else json.loads(pathlib.Path(args.request).read_text())
        data=json.loads((ROOT/'public/data/configurations.json').read_text())
        print(json.dumps(search_catalog(data,query),indent=2,ensure_ascii=False))
    except (ValueError,OSError) as error:
        print(json.dumps({'error':str(error)}),file=sys.stderr);sys.exit(1)
