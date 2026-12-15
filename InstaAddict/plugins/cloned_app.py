from InstaAddict.core.plugin_loader import Plugin

# Not really a plugin, but didn't want to add the parameter to core


class ClonedApp(Plugin):
    """Adds support for cloned apps"""

    def __init__(self):
        super().__init__()
        self.description = "Adds support for cloned apps"
        self.arguments = [
            {
                "arg": "--app-id",
                "nargs": None,
                "help": "provide app-id if using a custom/cloned app",
                "metavar": "com.instagram.android",
                "default": "com.instagram.android",
            },
            {
                "arg": "--use-cloned-app",
                "help": "use the cloned app instead of the official one, if the dialog box shows up",
                "action": "store_true",
            },
        ]
