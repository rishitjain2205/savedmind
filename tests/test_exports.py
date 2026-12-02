import json
import zipfile

from savedmind.exports import normalize_url, parse_json, read_export

CLASSIC = {
    "saved_saved_media": [
        {"title": "editwithsam", "string_map_data": {
            "Saved on": {"href": "https://www.instagram.com/reel/C9xYz123/", "timestamp": 1764400000}}},
        {"title": "chef.anna", "string_map_data": {
            "Saved on": {"href": "https://www.instagram.com/p/DAbc45678/", "timestamp": 1764300000}}},
    ]
}

LABELS = [
    {"timestamp": 1764500000, "media": [], "label_values": [
        {"label": "URL", "value": "https://www.instagram.com/reel/DNew11111/", "href": "https://www.instagram.com/reel/DNew11111/"},
        {"label": "Owner", "title": "", "dict": [{"dict": [
            {"label": "Username", "value": "fitwithraj"}, {"label": "Name", "value": "Raj"}]}]},
        {"label": "Caption", "value": "3 protein breakfasts under 5 minutes"},
    ]}
]

COLLECTIONS = {
    "saved_saved_collections": [
        {"title": "Collection", "string_map_data": {"Name": {"value": "Editing"},
                                                     "Creation Time": {"timestamp": 1764000000}}},
        {"title": "editwithsam", "string_map_data": {
            "Name": {"value": "editwithsam", "href": "https://www.instagram.com/reel/C9xYz123/"},
            "Added Time": {"timestamp": 1764400000}}},
        {"title": "Collection", "string_map_data": {"Name": {"value": "Food"}}},
        {"title": "chef.anna", "string_map_data": {
            "Name": {"value": "chef.anna", "href": "https://www.instagram.com/p/DAbc45678/"},
            "Added Time": {"timestamp": 1764300000}}},
    ]
}


def test_normalize_url_variants():
    assert normalize_url("https://www.instagram.com/reels/ABCdef12/?igsh=x")[1] == \
        "https://www.instagram.com/reel/ABCdef12/"
    assert normalize_url("https://instagram.com/someone/p/XYZ12345/")[2] == "p"
    assert normalize_url("https://example.com/reel/abc") is None


def test_classic_format():
    e = parse_json(CLASSIC)
    assert [x.shortcode for x in e] == ["C9xYz123", "DAbc45678"]
    assert e[0].owner == "editwithsam" and e[0].saved_at == 1764400000 and e[0].kind == "reel"


def test_label_values_format():
    (e,) = parse_json(LABELS)
    assert e.shortcode == "DNew11111"
    assert e.owner == "fitwithraj"
    assert e.caption == "3 protein breakfasts under 5 minutes"
    assert e.saved_at == 1764500000


def test_collections_assign_names():
    e = {x.shortcode: x for x in parse_json(COLLECTIONS)}
    assert e["C9xYz123"].collection == "Editing"
    assert e["DAbc45678"].collection == "Food"


def test_read_export_folder_and_zip_merge(tmp_path):
    folder = tmp_path / "instagram-me-2026-12-01" / "your_instagram_activity" / "saved"
    folder.mkdir(parents=True)
    (folder / "saved_posts.json").write_text(json.dumps(CLASSIC))
    (folder / "saved_collections.json").write_text(json.dumps(COLLECTIONS))
    (tmp_path / "unrelated.json").write_text(json.dumps({"x": "https://www.instagram.com/p/NOPE1234/"}))
    got = read_export(tmp_path)
    assert {e.shortcode for e in got} == {"C9xYz123", "DAbc45678"}
    assert {e.shortcode: e.collection for e in got}["C9xYz123"] == "Editing"
    assert got[0].saved_at >= got[1].saved_at  # newest first

    z = tmp_path / "export.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("your_instagram_activity/saved/saved_posts.json", json.dumps(LABELS))
    assert [e.shortcode for e in read_export(z)] == ["DNew11111"]


def _post(code, caption, owner_url, name, user, when, kind="reel"):
    link = f"https://www.instagram.com/{kind}/{code}/"
    return (f'<div><table><tr><td colspan="2">URL<div><a href="{link}">{link}</a></div></td></tr>'
            f'<tr><td>Caption</td><td>{caption}</td></tr>'
            f'<tr><td colspan="2"><div><h2>Owner</h2><table>'
            f'<tr><td>URL</td><td>{owner_url}</td></tr><tr><td>Name</td><td>{name}</td></tr>'
            f'<tr><td>Username</td><td>{user}</td></tr></table></div></td></tr></table>'
            f'<div>{when}</div></div>')


def _collection(name, *posts):
    return (f'<table><tr><td>Name</td><td>{name}</td></tr><tr><td>Type</td><td>Default</td></tr>'
            f'<tr><td>Update time</td><td>Jul 01, 2026 8:51 am</td></tr></table>' + "".join(posts))


HEAD = "<html><head><style>.x{}</style><title>Saved posts</title></head><body><main>"
HTML_POSTS = HEAD + _post("AAAAA11111", "Best ramen in Tokyo &amp; Osaka", "https://ramen.example",
                          "Ramen Guy", "ramen.guy", "Nov 30, 2026 7:37 pm") + _post(
    "BBBBB22222", "URL", "https://www.instagram.com/p/EVILEVIL99/", "Username", "photo.person",
    "Nov 29, 2026 6:13 am", kind="p") + "</main></body></html>"

HTML_COLLECTIONS = HEAD + _collection("recipes", _post("AAAAA11111", "x", "", "R", "ramen.guy", "")) + _collection(
    "travel", _post("CCCCC33333", "y", "", "T", "trav", "")) + "</main></body></html>"


def test_html_export(tmp_path):
    from savedmind.exports import parse_html

    posts = parse_html(HTML_POSTS)
    # A creator's website set to a post link, a caption saying "URL" and a display name saying
    # "Username" must not create saves or change fields.
    assert [p.shortcode for p in posts] == ["AAAAA11111", "BBBBB22222"]
    assert posts[0].owner == "ramen.guy" and posts[0].caption == "Best ramen in Tokyo & Osaka"
    assert posts[0].saved_at > posts[1].saved_at > 0
    assert posts[1].kind == "p" and posts[1].owner == "photo.person" and posts[1].caption == "URL"

    d = tmp_path / "your_instagram_activity" / "saved"
    d.mkdir(parents=True)
    (d / "saved_posts.html").write_text(HTML_POSTS)
    (d / "saved_collections.html").write_text(HTML_COLLECTIONS)
    merged = {e.shortcode: e for e in read_export(tmp_path)}
    assert set(merged) == {"AAAAA11111", "BBBBB22222", "CCCCC33333"}
    assert merged["AAAAA11111"].collection == "recipes"
    assert merged["CCCCC33333"].collection == "travel"
    assert merged["AAAAA11111"].saved_at == posts[0].saved_at  # "Update time" is not a save time
