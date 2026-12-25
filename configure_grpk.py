"""Add the official downloadable GRPK vector layers to a local map configuration."""
import argparse
import json
from pathlib import Path

import fiona

CREDIT = 'GRPK © SSVA, adapted (CC BY 4.0), data.gov.lt/datasets/3424/'
TRACKS = ['gc15', 'gc16', 'dc2']
WATER = ['hd1', 'hd2', 'hd3', 'hd4', 'hd5', 'hd9']
WETLANDS = ['hd6', 'ms0hd6']


def configure(config, database, runtime_path):
    def layer(name, kind, **options):
        with fiona.open(database, layer=name) as source:
            if source.crs.to_epsg() != 3346:
                raise ValueError(f'Unexpected CRS for {name}: {source.crs}')
            for field in ('name_field', 'class_field'):
                if field in options and options[field] not in source.schema['properties']:
                    raise ValueError(f'{name} has no {options[field]} field')
        return dict(path=runtime_path, layer=name, kind=kind, **options)

    wetland = layer('PLOTAI', 'wetlands', class_field='GKODAS', include_classes=WETLANDS)
    forest_lines = layer('MISKAS_L', 'forest_line', class_field='GKODAS', include_classes=['lp3'])
    groups = config.setdefault('vector_groups', {})
    groups['grpk'] = [
        layer('PLOTAI', 'forest', class_field='GKODAS', include_classes=['ms0']),
        wetland,
        layer('PLOTAI', 'water', class_field='GKODAS', include_classes=WATER),
        layer('HIDRO_L', 'water', class_field='GKODAS', exclude_classes=['fhc1', 'fhc3']),
        layer('PASTAT', 'building'),
        layer('KELIAI', 'road', class_field='GKODAS', exclude_classes=TRACKS),
        layer('KELIAI', 'track', class_field='GKODAS', include_classes=TRACKS),
        forest_lines,
        layer('KELIAI', 'name', name_field='VARDAS'),
    ]
    if 'VIETOV_T' in fiona.listlayers(database):
        groups['grpk'].insert(-1, layer('VIETOV_T', 'name', name_field='VARDAS',
                                        class_field='ANTR', exclude_classes=['A','T']))
    if not config.get('sources'):
        config['sources'] = groups['grpk']
    groups['forest_boundaries'] = [
        layer('PLOTAI', 'forest_boundary', class_field='GKODAS', include_classes=['ms0','ms0hd6'])
    ]
    groups['wetlands'] = [wetland]
    groups['forest_lines'] = [forest_lines]
    config.setdefault('group_attribution', {}).update(
        grpk=CREDIT, wetlands=CREDIT, forest_lines=CREDIT, forest_boundaries=CREDIT
    )
    if not config.get('attribution'):
        config['attribution'] = CREDIT
    return config


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--runtime-path')
    args = parser.parse_args()
    base = json.loads(args.config.read_text()) if args.config else {}
    runtime_path = args.runtime_path or str(args.database.resolve())
    config = configure(base, args.database, runtime_path)
    args.output.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n')
