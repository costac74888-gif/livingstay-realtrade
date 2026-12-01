"""Run the existing missing-title collector with a request-level regular budget."""
import runpy
import sys
from pathlib import Path


def reserve_request(_url):
    from quota_policy import QuotaExhausted, claim_building_hub_request, regular_cap
    try:
        claim_building_hub_request(cap=regular_cap("building_hub"))
    except QuotaExhausted:
        print('{"state": "waiting_quota", "source": "building_hub"}', flush=True)
        # BaseException deliberately escapes per-building error handlers. Do not
        # mark thousands of unqueried buildings as provider failures.
        raise SystemExit(75)


def main():
    import building_registry
    target = Path(__file__).with_name("backfill_title_info.py")
    sys.argv = [str(target), *sys.argv[1:]]
    with building_registry.observe_requests(reserve_request):
        runpy.run_path(str(target), run_name="__main__")


if __name__ == "__main__":
    main()
