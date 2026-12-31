from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core import checks
from django.template import engines
from django.template.exceptions import TemplateDoesNotExist, TemplateSyntaxError


@checks.register()
def check_all_project_templates(app_configs, **kwargs):
    engine = engines['django']
    errors = []
    checked_dirs = [Path(d) for d in settings.TEMPLATES[0]['DIRS']] + [
        Path(app_config.path) / 'templates'
        for app_config in apps.get_app_configs()
        if (Path(app_config.path) / 'templates').is_dir()
    ]
    for template_dir in checked_dirs:
        if not template_dir.is_dir():
            continue
        for path in sorted(template_dir.rglob('*.html')):
            name = path.relative_to(template_dir).as_posix()
            try:
                engine.get_template(name)
            except (TemplateSyntaxError, TemplateDoesNotExist) as exc:
                errors.append(
                    checks.Error(
                        f'Template {name} failed to compile: {exc}',
                        id='blog.E001',
                    )
                )
    return errors
