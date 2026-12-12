"""Inventory existing sources without inventing species or health labels.

This audit deliberately does not start training on unverified folder labels.
Legacy crawl exclusion was established by visual inspection of all ten images.
"""
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'disease_data/whiteleg_signs_audit_v1'
SIGNS=['white_spots_on_carapace','opaque_white_muscle','dark_gill_region']


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/'audit.json'
    if target.exists():raise FileExistsError(target)
    disease=json.loads((ROOT/'disease_data/curated_v1/manifest.json').read_text())
    cife=json.loads((ROOT/'disease_data/cife_day_v1/manifest.json').read_text())
    github=json.loads((ROOT/'disease_data/external/github_shrimp_exploratory_v2/manifest.json').read_text())
    species=json.loads((ROOT/'datasets_curated_v1/manifest.json').read_text())
    species=[r for r in species if r['label']=='the_chan_trang' and r['split'] in ['train','val','test']]
    inventory=[]
    for r in disease:
        inventory.append(dict(path=str(Path('disease_data/curated_v1')/r['path']),source=r['source'],
                              source_label=r['label'],source_split=r['split'],file_sha256=r['file_sha256'],
                              species_evidence='source_declares_tiger_shrimp' if r['source']=='tiger' else 'not_individually_annotated',
                              eligible_for_whiteleg_training=False,
                              reason='wrong_species_tiger_shrimp' if r['source']=='tiger' else 'whiteleg_species_not_verified',
                              reviewed_sign_labels={s:None for s in SIGNS}))
    for r in cife:
        inventory.append(dict(path=r['path'],source='cife_v5',source_label=r['label'],source_split=r['split'],
                              file_sha256=r['file_sha256'],eligible_for_whiteleg_training=False,
                              species_evidence='not_individually_annotated',reason='species_and_sign_label_verification_missing',
                              reviewed_sign_labels={s:None for s in SIGNS}))
    for r in github:
        inventory.append(dict(path=str(Path('disease_data/external/github_shrimp_exploratory_v2')/r['path']),
                              source='github_exploratory',source_label=r.get('source_label'),
                              eligible_for_whiteleg_training=False,reason='species_sign_labels_and_training_licence_not_verified',
                              reviewed_sign_labels={s:None for s in SIGNS}))
    for r in species:
        inventory.append(dict(path=str(Path('datasets_curated_v1')/r['output_path']),source='species_classifier_dataset',
                              source_label=r['label'],source_split=r['split'],file_sha256=r['file_sha256'],
                              eligible_for_whiteleg_training=False,reason='species_folder_label_is_not_a_health_or_sign_annotation',
                              reviewed_sign_labels={s:None for s in SIGNS}))
    legacy=[]
    for path in sorted((ROOT/'datasets/shrimp_diseases').rglob('*.jpg')):
        row=dict(path=str(path.relative_to(ROOT)),file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                 source='legacy_crawl',source_label=path.parent.name,eligible_for_whiteleg_training=False,
                 reason='visually_reviewed_non_shrimp_white_background_or_colour_swatch',
                 reviewer='assistant_visual_inspection_of_all_10_images',reviewed_sign_labels={s:None for s in SIGNS})
        legacy.append(row);inventory.append(row)
    assert len(legacy)==10, 'Review updated legacy images before reusing exclusions'
    report=dict(status='insufficient_verified_whiteleg_sign_data',training_started=False,checkpoint_created=False,
                production_enabled=False,target_species='Penaeus (Litopenaeus) vannamei',
                proposed_signs=SIGNS,selected_for_training=[],
                eligible_images_per_sign={s:0 for s in SIGNS},
                audited_candidate_records=len(inventory),counts_by_source=dict(Counter(r['source'] for r in inventory)),
                legacy_visually_rejected=len(legacy),whiteleg_species_folder_candidates=len(species),
                label_policy='Unknown stays null, never becomes a negative. Source disease labels are not automatically species labels or reviewed visual-sign labels.',
                reason='No existing source jointly establishes target species, reviewed visual sign and eligible training provenance for three signs. Tiger images cannot be silently relabelled whiteleg. Classification images cannot be assumed healthy.',
                limitations='This is an evidence audit, not proof that no whiteleg shrimp occurs in unverified sources. Does not re-review every disease image visually. Derived crops/augmentations excluded as new independent data.')
    for name,obj in [('audit.json',report),('candidate_inventory.json',inventory),('legacy_exclusions.json',legacy)]:
        (OUT/name).write_text(json.dumps(obj,indent=2),encoding='utf-8')
    template=dict(image_path='',source_url='',licence='',species='Penaeus vannamei',species_evidence='',
                  specimen_id='',capture_session='',farm_id='',signs={s:None for s in SIGNS},
                  sign_review_evidence='',reviewer='',visible_regions=[],clinical_confirmation=None,
                  notes='One animal may show multiple signs. Null means unobservable/unreviewed; false requires observation of the relevant region. Do not infer healthy status from species identity.')
    (OUT/'annotation_template.json').write_text(json.dumps(template,indent=2))
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
