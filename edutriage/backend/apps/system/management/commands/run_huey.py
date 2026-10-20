"""Run the queue consumer.

Wraps Huey's own ``run_huey`` command so the worker also keeps a heartbeat
alive while it is idle (the health endpoint uses it to show "worker online").
"""

from huey.contrib.djhuey.management.commands.run_huey import Command as HueyCommand

from apps.system.heartbeat import start_heartbeat_thread


class Command(HueyCommand):
    help = "Run the queue consumer (with a worker heartbeat)"

    def handle(self, *args, **options):
        # Huey only autodiscovers "<app>/tasks.py".  The pipeline jobs live in
        # the adapter package, so they are imported here to register them.
        import apps.curriculum.tasks  # noqa: F401
        import pipeline_adapter.jobs  # noqa: F401

        start_heartbeat_thread()
        return super().handle(*args, **options)
