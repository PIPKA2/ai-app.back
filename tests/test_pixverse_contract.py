from pixverse_worker import PixverseEndpoint, PixverseTaskStatus


def test_documented_endpoints_are_relative_and_unique() -> None:
    paths = [endpoint.value for endpoint in PixverseEndpoint]
    assert len(paths) == len(set(paths))
    assert all(path.startswith("/openapi/v2/") for path in paths)
    assert PixverseEndpoint.STATUS.format(video_id=123) == "/openapi/v2/video/result/123"


def test_documented_status_codes_do_not_inherit_legacy_codes() -> None:
    assert {status.value for status in PixverseTaskStatus} == {1, 5, 7, 8}
