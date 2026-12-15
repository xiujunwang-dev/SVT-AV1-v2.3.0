"""Run every enabled API test and flag regressions from the v2.3.0 tag."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


# The release's parameter tests predate changes to defaults and validation.
# Keep running them and report their assertion counts until they are updated.
BASELINE = {
    'EncParamEncModeTest': 2,
    'EncParamIntraPeridLenTest': 1,
    'EncParamHierarchicalLvlTest': 3,
    'EncParamPredStructTest': 1,
    'EncParamQPTest': 1,
    'EncParamRateCtrlModeTest': 1,
    'EncParamSceneChangeDectTest': 1,
    'EncParamTargetBitRateTest': 2,
    'EncParamMaxQPAllowTest': 1,
    'EncParamMinQPAllowTest': 1,
    'EncParamLevelTest': 5,
}


def main(directory):
    binary = Path(directory) / ('SvtAv1ApiTests.exe' if os.name == 'nt' else 'SvtAv1ApiTests')
    if os.name != 'nt':
        binary.chmod(binary.stat().st_mode | 0o100)
    with tempfile.TemporaryDirectory() as work:
        report = Path(work) / 'api.xml'
        result = subprocess.run([str(binary), f'--gtest_output=xml:{report}'])
        if result.returncode not in (0, 1) or not report.is_file():
            sys.exit('The API test executable did not finish normally.')
        root = ET.parse(report).getroot()

    cases = [case for case in root.iter('testcase') if case.get('status') == 'run']
    if not cases or root.get('errors') != '0':
        sys.exit('Invalid or empty API test report.')
    failures = 0
    for case in cases:
        count = len(case.findall('failure'))
        if not count:
            continue
        failures += 1
        suite, name = case.get('classname'), case.get('name')
        allowed = BASELINE.get(suite, 0) if name == 'run_paramter_check' else 0
        if count > allowed:
            sys.exit(f'::error::{suite}.{name} failed {count} assertions (baseline {allowed})')
        print(f'::warning::{suite}.{name} failed {count} assertions (v2.3.0 baseline {allowed})')
    if failures != int(root.get('failures')) or result.returncode != int(bool(failures)):
        sys.exit('API test exit code and XML results disagree.')
    print(f'Ran {len(cases)} API tests with {failures} known failures.')


if __name__ == '__main__':
    main(sys.argv[1])
