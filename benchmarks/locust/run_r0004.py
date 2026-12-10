"""R0004 run label: fresh native 100-candidate generation, same guarded journey."""
import argparse
import json
import shutil

from . import run_r0003 as workflow
from . import prepare_r0003 as prep


def preflight(cli):
    for attempt in range(2):
        try:
            output = prep.ssh(cli,prep.preparation_source(100,1,read_only=True))
        except prep.PreparationError as error:
            if attempt==0 and str(error)=="fixture_preflight_benchmark_policy_expired":
                workflow.ensure_boot(cli)
                continue
            raise
        state = workflow.marker(output,"MADAAR_PREFLIGHT:")
        if "MADAAR_PREFLIGHT_READY" not in output.splitlines():
            raise ValueError("Preflight rejected.")
        print(json.dumps({"preflight":"PASSED","run_label":"R0004",
                          "exam_code":"CAPACITY-V1-100-R0001","cohort":100,
                          "question_count":100,"remote_state":state}),flush=True)
        return
    raise ValueError("Preflight rejected.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acknowledge-create-and-run-staging-100",action="store_true",required=True)
    parser.parse_args(argv)
    try:
        cli = shutil.which("railway.cmd") or shutil.which("railway")
        if not cli:
            raise ValueError()
        preflight(cli)
        return workflow.run(100,1,"r0004")
    except (Exception,KeyboardInterrupt) as error:
        report = {"phase":workflow.PHASE,"preparation_phase":prep.PHASE,
                  "reason":str(error) if isinstance(error,prep.PreparationError) else "operation_failed"}
        if isinstance(error,prep.PreparationError) and hasattr(error,"metadata"):
            report["remote_state"] = error.metadata
        print(json.dumps(report,sort_keys=True))
        print("CAPACITY_100_ENVIRONMENT_FAIL")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
