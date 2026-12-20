"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.modules.test_myvideos_version"""
from resources.lib.modules.globals import pick_myvideos_version as pick

# Kodi 22 BETA1: alpha's 146 and Kodi 21's 131 left behind.
assert pick([131, 146, 150], 146, None) == 150
# Kodi 21 after a rolled-back Kodi 22 upgrade: ignore 146+.
assert pick([131, 146, 150], 131, 146) == 131
# No file yet (first start): fall back to the known version.
assert pick([], 131, 146) == 131
# Unknown future Kodi with no folder match.
assert pick([], None, None) is None
print("ok")
