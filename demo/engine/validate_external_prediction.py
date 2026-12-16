import json,sys
from pathlib import Path
from CV_HANDOFF.validate_prediction import validate
try:
 rows=validate(json.loads(Path(sys.argv[1]).read_bytes()))
 print('VALID',len(rows))
except Exception as e:
 print('INVALID_INPUT',str(e));sys.exit(1)
