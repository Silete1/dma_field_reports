from . import models
from . import wizards


def post_init_hook(env):
    from .models.dma_fr_seed import add_form_headers, seed_value_maps

    seed_value_maps(env)
    add_form_headers(env)
