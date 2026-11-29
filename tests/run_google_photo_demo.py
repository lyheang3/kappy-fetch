"""Local browser demo that never contacts Google; test use only."""
import os
from unittest.mock import patch
import google_photos as gp
import server
from test_google_photos import AUTHOR, CFG, MEDIA, SOURCE, place

def fake(url,key,payload=None,mask=None):
    if payload:
        query = payload["textQuery"]
        if "wat chocolate" in query.lower() and "#64 " in query:
            return {"places":[place("OTHER_BRANCH",address="207 Street 360, Phnom Penh"),
                              place(venue_name="WAT Chocolate Store & Café BKK1")]}
        return {"places":[]}
    return {"photoUri":MEDIA}

if __name__ == "__main__":
    with patch.dict(os.environ, CFG), patch.object(gp,"_request",side_effect=fake):
        raise SystemExit(server.main())
