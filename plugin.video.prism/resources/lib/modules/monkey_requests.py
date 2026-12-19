"""
Module to handle blocking of requests from providers
Set PRE_TERM_BLOCK to True when you want to force providers from making requests using the requests package
"""
import sys

import requests

from resources.lib.modules.exceptions import PreemptiveCancellation

PRE_TERM_BLOCK = False


def _called_from_provider():
    # Plain frame walk: inspect.stack() resolves source lines for every frame and stalled scraping threads.
    frame = sys._getframe(2)
    while frame is not None:
        filename = frame.f_code.co_filename
        if "providerModules" in filename or "providers" in filename:
            return True
        frame = frame.f_back
    return False


def _monkey_check(method):
    def do_method(*args, **kwargs):
        """
        Wrapper method
        :param args: args
        :param kwargs: kwargs
        :return: func results
        """
        if PRE_TERM_BLOCK and _called_from_provider():
            raise PreemptiveCancellation('Pre-emptive termination has stopped this request')

        return method(*args, **kwargs)

    return do_method


# Monkey patch the common requests calls

requests.get = _monkey_check(requests.get)
requests.post = _monkey_check(requests.post)
requests.head = _monkey_check(requests.head)
requests.delete = _monkey_check(requests.delete)
requests.put = _monkey_check(requests.put)

requests.Session.get = _monkey_check(requests.Session.get)
requests.Session.post = _monkey_check(requests.Session.post)
requests.Session.head = _monkey_check(requests.Session.head)
requests.Session.delete = _monkey_check(requests.Session.delete)
requests.Session.put = _monkey_check(requests.Session.put)
