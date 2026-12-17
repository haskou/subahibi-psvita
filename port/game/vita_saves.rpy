# Some Vita3K ports (such as the Nintendo Switch build) give the game a clock
# that starts at the UNIX epoch. Ren'Py stamps every member of a save file with
# the current time, and ZIP cannot store dates before 1980, so every save
# failed with "ZIP does not support timestamps before 1980". Such dates are
# moved to the earliest date ZIP can store; correct clocks are left untouched.

init -1500 python:
    def vita_clamp_zip_dates():
        import zipfile

        if getattr(zipfile.ZipInfo, "vita_clamped", False):
            return

        earliest = (1980, 1, 1, 0, 0, 0)
        original = zipfile.ZipInfo.__init__

        def __init__(self, filename="NoName", date_time=earliest):
            if tuple(date_time) < earliest:
                date_time = earliest
            original(self, filename, date_time)

        zipfile.ZipInfo.__init__ = __init__
        zipfile.ZipInfo.vita_clamped = True

    vita_clamp_zip_dates()
