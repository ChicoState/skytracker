# Downloads one photo for each constellation.
# You only need to run this once, from the main skytracker folder:
#   python3 implementation/download_constellation_images.py
#
# Photo credit: E. Slawik/NOIRLab/NSF/AURA/M. Zamani (CC BY 4.0)

import os
import urllib.request

folder = "django_skytracker/static/skytracker/constellations/"
website = "https://storage.noirlab.edu/media/archives/images/thumb700x/"

names = [
    "andromeda", "antlia", "apus", "aquarius", "aquila", "ara", "aries",
    "auriga", "bootes", "caelum", "camelopardalis", "cancer",
    "canes-venatici", "canis-major", "canis-minor", "capricornus", "carina",
    "cassiopeia", "centaurus", "cepheus", "cetus", "chamaeleon", "circinus",
    "columba", "coma-berenices", "corona-austrina", "corona-borealis",
    "corvus", "crater", "crux", "cygnus", "delphinus", "dorado", "draco",
    "equuleus", "eridanus", "fornax", "gemini", "grus", "hercules",
    "horologium", "hydra", "hydrus", "indus", "lacerta", "leo", "leo-minor",
    "lepus", "libra", "lupus", "lynx", "lyra", "mensa", "microscopium",
    "monoceros", "musca", "norma", "octans", "ophiuchus", "orion", "pavo",
    "pegasus", "perseus", "phoenix", "pictor", "pisces", "piscis-austrinus",
    "puppis", "pyxis", "reticulum", "sagitta", "sagittarius", "scorpius",
    "sculptor", "scutum", "serpens-caput", "serpens-cauda", "sextans",
    "taurus", "telescopium", "triangulum", "triangulum-australe", "tucana",
    "ursa-major", "ursa-minor", "vela", "virgo", "volans", "vulpecula",
]

# Make the folder if it is not there yet
os.makedirs(folder, exist_ok=True)

for name in names:
    # Three photos are named differently on the website
    website_name = name
    if name == "canes-venatici":
        website_name = "canesVenatici"
    if name == "corona-borealis":
        website_name = "coronaBorealis"
    if name == "corona-austrina":
        website_name = "corona-australis"

    url = website + website_name + "-ann.jpg"
    urllib.request.urlretrieve(url, folder + name + ".jpg")
    print("Downloaded", name)

print("Done!", len(names), "photos saved")
