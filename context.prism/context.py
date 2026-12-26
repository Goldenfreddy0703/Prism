import sys


def context(argv):
    arg = argv[1]

    if arg == "quickResume":
        from resources.lib.action.plugin import QuickResume

        QuickResume().execute()
    elif arg == "shuffle":
        from resources.lib.action.plugin import ShufflePlay

        ShufflePlay().execute()
    elif arg == "playFromRandomPoint":
        from resources.lib.action.plugin import PlayFromRandomPoint

        PlayFromRandomPoint().execute()
    elif arg == "rescrape":
        from resources.lib.action.media import RescrapeItem

        RescrapeItem().execute()
    elif arg == "rescrape_ss":
        from resources.lib.action.media import RescrapeAndSourceSelect

        RescrapeAndSourceSelect().execute()
    elif arg == "sourceSelect":
        from resources.lib.action.media import SourceSelect

        SourceSelect().execute()
    elif arg == "findRecommendations":
        from resources.lib.action.plugin import FindRecommendations

        FindRecommendations().execute()
    elif arg == "findRelations":
        from resources.lib.action.plugin import FindRelations

        FindRelations().execute()
    elif arg in ("simklManager", "watchlistManager"):
        from resources.lib.action.plugin import SimklManager

        SimklManager().execute()
    elif arg == "markFolderWatched":
        from resources.lib.action.plugin import MarkFolderWatched

        MarkFolderWatched().execute()
    elif arg == "markFolderUnwatched":
        from resources.lib.action.plugin import MarkFolderUnwatched

        MarkFolderUnwatched().execute()
    else:
        from resources.lib.tools import log_error

        log_error(f"No context action found for {arg}.")


if __name__ == "__main__":
    context(sys.argv)
