import io
import json
from urllib.error import HTTPError
from unittest.mock import patch

import pytest
from PIL import Image

import api
import render

BOUNDS = (386000, 6059000, 390000, 6063000)


def metadata(**changes):
    data = dict(extent=dict(zip(("xmin", "ymin", "xmax", "ymax"), BOUNDS)))
    return io.BytesIO(json.dumps({**data, **changes}).encode())


def test_retry_interrupted_image_only():
    data = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(data, format="PNG")
    data.seek(0)
    with patch(
        "urllib.request.urlopen", side_effect=[metadata(), TimeoutError(), data]
    ) as call:
        image = render.fetch("topo", 32635, BOUNDS, (32, 32))
    assert image.size == (32, 32)
    assert [c.args[0].full_url.split("f=")[-1] for c in call.call_args_list] == [
        "json",
        "image",
        "image",
    ]


@pytest.mark.parametrize(
    "status,headers", [(403, {}), (429, {}), (503, {"Retry-After": "60"})]
)
def test_provider_limits_do_not_trigger_margin_or_network_retries(status, headers):
    error = HTTPError("https://www.geoportal.lt/", status, "Denied", headers, None)
    with (
        patch.dict("os.environ", {"ALLOW_REMOTE": "1"}),
        patch("api.config", return_value={"approved_remote": ["topo"]}),
        patch("urllib.request.urlopen", side_effect=error) as call,
    ):
        with pytest.raises(api.HTTPException) as failed:
            api.render_request(
                api.Sheet(base="topo"), True, "test", include_margin=True
            )
    assert failed.value.status_code == 502 and "TOP50LKS" in failed.value.detail
    assert call.call_count == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"width": 1000},
        {"extent": dict(xmin=float("nan"), ymin=6059000, xmax=390000, ymax=6063000)},
    ],
)
def test_invalid_provider_metadata_stays_blocked(bad):
    with patch("urllib.request.urlopen", return_value=metadata(**bad)) as call:
        with pytest.raises(render.ProviderUnavailable):
            render.fetch("topo", 32635, BOUNDS, (32, 32))
    assert call.call_count == 1


def test_empty_print_area_with_nonempty_drag_margin():
    def outside_only(s, g):
        image = Image.new("RGB", g[-2:], "white")
        image.putpixel((0, 0), (0, 0, 0))
        return image, "test"

    with patch("api.image", outside_only), pytest.raises(api.HTTPException) as failed:
        api.render_request(api.Sheet(base="aerial2"), True, "test", include_margin=True)
    assert failed.value.status_code == 422 and "ORT2LT" in failed.value.detail
