
# -*- coding: utf-8 -*-
"""
Created on Sun May 29 15:25:06 2022

@author: amotsn
"""

import sys
import os
import glob
import rasterio
import json
import timeit

import numpy    as np
import cupy     as cp
import os.path  as os_path
import openpyxl as xl

from typing  import List
from pathlib import Path

# def tqdm(x):
#     return x
from tqdm import tqdm

args = {}

def get_xl_col(excel_file: Path, cell_reference: str):
    '''reads a series of cell values from an Excel workbook.
      The 1st cell is the one whose reference in given.
      The 2nd is the one blow it and so on until the last none empty cell.'''
    workbook = xl.load_workbook(excel_file)
    sheet = workbook.active
    row1 = int(cell_reference[1]) # assuming col < AA
    assert sheet is not None
    column = sheet[cell_reference[0]]
    cells = []
    for row_no in range(row1 - 1, len(column)):
        cell = column[row_no]
        cells.append(cell.value)
    workbook.close()    
    return cells

def adapt_oem_data(orig_target_dir, out_dir, field_root_dir):
    '''This function creates new adaptation files for HS images. 
    Assuming the oem's 30% file is correct
    we create new 5% and 54% files that would fit the 30% file'''

    orig_target_dir = Path(orig_target_dir)

    cell1_orig  = 'B2'
    cell1_field = 'D2'
    cell1_new   = 'B2'

    field_sub_dirs = list_leaf_dirs(field_root_dir)
    
    for fl_dir in field_sub_dirs:
        field_xl_05 = fl_dir / "05.xlsx"
        field_xl_30 = fl_dir / "30.xlsx"
        field_xl_54 = fl_dir / "54.xlsx"
        new_dir_path = fl_dir / out_dir
        if not new_dir_path.exists():
            new_dir_path.mkdir()

        field_values_30 = get_xl_col(field_xl_30, cell1_field)
        field_values_05 = None
        field_values_54 = None
        new_xl_05 = None
        sheet_05 = None
        new_xl_05_path = None
        new_xl_54 = None
        sheet_54 = None
        new_xl_54_path = None

        if field_xl_05.exists():
            field_values_05 = get_xl_col(field_xl_05, cell1_field)
            # create the new 5% file
            new_xl_05 = xl.Workbook()
            sheet_05 = new_xl_05.active
            assert sheet_05 is not None
            sheet_05.append(["Basic", "Stats", "Min", "Max", "Mean", "StdDev"]) #1st row
            new_xl_05_path = new_dir_path / "05.xlsx"

        if field_xl_54.exists():
            field_values_54 = get_xl_col(field_xl_54, cell1_field)
            # create the new 54% file
            new_xl_54 = xl.Workbook()
            sheet_54 = new_xl_54.active
            assert sheet_54 is not None
            sheet_54.append(["Basic", "Stats", "Min", "Max", "Mean", "StdDev"]) #1st row
            new_xl_54_path = new_dir_path / "54.xlsx"
        
        orig_30_xl = orig_target_dir / '30.xlsx'
        orig_30_values = get_xl_col(orig_30_xl, cell1_orig)
        
        for i in range(224):
            target_read_30 = field_values_30[i]
            oem_perc_30 = orig_30_values[i]
            full_refl = target_read_30 / oem_perc_30

            if field_values_05 is not None:
                target_read_05 = field_values_05[i]
                new_perc_05 = target_read_05 / full_refl
                assert sheet_05 is not None
                sheet_05.append([None,None,None,None,new_perc_05])

            if field_values_54 is not None:
                target_read_54 = field_values_54[i]
                new_perc_54 = target_read_54 / full_refl
                assert sheet_54 is not None
                sheet_54.append([None,None,None,None,new_perc_54])
                
        # save new Excel file(s)
        if field_values_05 is not None:
            assert new_xl_05 is not None
            new_xl_05.save(str(new_xl_05_path))
        if field_values_54 is not None:
            assert new_xl_54 is not None
            new_xl_54.save(str(new_xl_54_path))

def list_leaf_dirs(root: str) -> 'List[Path]':
    root_path = Path(root)
    leaf_dirs: List[Path] = []

    if not root_path.is_dir():
        return []

    for item in root_path.iterdir():
        leaf_dirs.extend(list_leaf_dirs(str(item)))

    if not leaf_dirs:
        return [root_path]

    return leaf_dirs

def load_json(file_path: str):
    json_file = open(file_path, "r")
    obj = json.load(json_file)
    json_file.close()
    return obj

def calc_multipliers(field_file_name, field_cell_1, OEM_file_name, OEM_cell_1, band_count):
    field_file = xl.load_workbook(field_file_name)
    field_sheet = field_file.worksheets[0] # ['Sheet1']
    field_dolumn = field_sheet[field_cell_1[0]]
    
    if not os.path.isabs(OEM_file_name):
        OEM_file_name = os.path.join(os.getcwd(), OEM_file_name)
    OEM_file = xl.load_workbook(OEM_file_name)
    OEM_sheet = OEM_file.worksheets[0]
    OEM_column = OEM_sheet[OEM_cell_1[0]]
    
    multipliers = []
    
    for i in range(0, band_count):
        a = field_dolumn[i + int(field_cell_1[1])-1].value
        b = OEM_column[  i + int(OEM_cell_1  [1])-1].value
        assert isinstance(a, int) or isinstance(a, float), f"Expected float for 'a', got {type(a)}"
        assert isinstance(b, int) or isinstance(b, float), f"Expected float for 'b', got {type(b)}"
        multipliers.append(b/a)
    #print(multipliers)
    return multipliers

def adapt_tiff_file(in_file: str, out_file: str, multipliers: list[float]):
    global args
    nodata_value = args["no data value"]    
    band_count = 224 # <========== todo magic number
    giga = 2 ** 30
    memory_limit  = args["memory limit"] * giga
    file_size = Path(in_file).stat().st_size
    chunk_size: int = 1
    one_chunk = False

    if file_size > memory_limit:
        chunk_size = int( (memory_limit * band_count) / file_size)
    else:
        one_chunk = True
    
    with rasterio.open(in_file) as image:
        metadata = image.meta.copy()
        metadata['dtype'] = 'float32'
        metadata['nodata'] = nodata_value
        band_count = metadata['count']
        nd_sample_count = 10
        nodata_pixels = None
        nodata_smpl_idxs = ndsi = list(range(24,136,int((136-24) / nd_sample_count)))
        with rasterio.open(out_file, 'w', **metadata) as new_file:
            if one_chunk:
                bands = image.read()
                prt_hist(bands)
                bands = np.transpose(bands, (1,2,0))
                nodata_samples = bands[:,:, ndsi]
                nodata_pixels = np.all(nodata_samples==0, axis=2)
                new_bands = adapt_bands(bands, multipliers)
                apply_nodata(new_bands, nodata_pixels, nodata_value)
                # visualise(new_bands, (10,10,4))
                prt_hist(new_bands, (10, 10, 4))
                new_bands = np.transpose(new_bands,(2,0,1))
                new_file.write(new_bands)
            else:
                # gather nodata pixels
                nodata_pixels = None
                samples = np.stack([image.read(b) for b in ndsi])
                nodata_pixels = np.all(samples == 0, axis=0)
                samples = None
                # for each chunk:
                for i in tqdm(range(0, band_count, chunk_size)):
                    last_ndx = min(i+chunk_size+1, band_count+1)
                    rng = range(i+1, last_ndx)
                    bands = image.read(range(i+1, last_ndx))
                    bands = np.transpose(bands,(1,2,0))
                    new_bands = bands * multipliers[i:i+chunk_size]
                    apply_nodata(new_bands, nodata_pixels, nodata_value)
                    new_bands = np.transpose(new_bands, (2,0,1))
                    new_file.write(new_bands, indexes=range(i+1, last_ndx))

def prt_hist(array: np.ndarray, slicer: tuple|None = None):
    '''print a histogram of data in a 3d array'''
    return
    if slicer:
        array = get_heart(array, slicer)

    arr_1d = np.ravel(array)
    counts, bins = np.histogram(arr_1d)
    print('============================================')
    print(*bins,   sep = ', ')
    print(*counts, sep = ', ')
    print('============================================')

def get_heart(array: np.ndarray, slicer: tuple) -> np.ndarray:
    '''get the n X m X l middle cells of a 3d array'''
    shp = array.shape
    first_cell_x = c1x =  int((shp[0] - slicer[0]) / 2)
    first_cell_y = c1y =  int((shp[1] - slicer[1]) / 2)
    first_cell_z = c1z =  int((shp[2] - slicer[2]) / 2)
    slyce = array[c1x:c1x+slicer[0] , c1y:c1y+slicer[1] , c1z:c1z+slicer[2]]
    return slyce

def visualise(hs_bands, slicer = (10,10,5)):
    '''print a slice of a numpy array that contains data of a hyper spectral tiff data'''
    # calculate the 1st and last index in every dimension
    shp = hs_bands.shape
    first_cell_x = c1x =  int((shp[0] - slicer[0]) / 2)
    first_cell_y = c1y =  int((shp[1] - slicer[1]) / 2)
    first_cell_z = c1z =  int((shp[2] - slicer[2]) / 2)
    slyce = hs_bands[c1x:c1x+slicer[0] , c1y:c1y+slicer[1] , c1z:c1z+slicer[2] ]
    print(slyce)
    slyce = np.transpose(slyce, (2,0,1))
    print(slyce)
    
def apply_nodata(bands: np.ndarray, mask: np.ndarray, value: float):
    bands = np.where (mask[:,:,None], value, bands)

def adapt_bands(bands: np.ndarray, multipliers: list[float]):
    # verify that the arrays' dimensions match
    band_count = bands.shape[2]
    if band_count != len(multipliers):
        raise ValueError("parameter mismatch")
    return bands * multipliers

def get_xl_file(directory: str) -> str:
    '''Finds and retrieves the absolute path of the 1st xlsx file in the given directory'''
    if not os_path.isdir(directory):
        raise ValueError('Not a directory: [' + directory + ']')
    files = glob.glob(directory + '/*.xlsx')
    if len(files) == 0:
        raise ValueError("couldn't find any xlsx file in: \r\n" + directory)
    return files[0]
    pass

def get_refl_file_path( refl_dir: str, file_arg_name: str) -> str:
    if file_arg_name == "*.xlsx":
        return get_xl_file(refl_dir)
    if os_path.isabs(file_arg_name):
        return file_arg_name
    return os_path.join(refl_dir, file_arg_name)

def main():
    if len(sys.argv) == 0:
        print("Error - No arguments passed.")
        return
    arg_file = sys.argv[1]
    global args
    args = load_json(arg_file)

    dir_list_file_name = args["dir_list_file"]
    print("reading " + dir_list_file_name)

    list_file = open(dir_list_file_name, 'r')
    directories: list[str] = list_file.readlines()

    for directory in directories:
        directory = directory.rstrip("\n")
        directory = directory.rstrip("\r")
        
        measured_refl_xl = get_refl_file_path(directory, args["reflect_read_xl_file"])

        targets_dir = args["OEM_targets_dir"]
        target_file = os.path.basename(measured_refl_xl)
        OEM_data_xl_file = os.path.join (targets_dir, target_file)
        band_count = args["band_count"]
        multipliers = calc_multipliers(\
            measured_refl_xl,\
            args["reflect_read_1st_cell"],\
            OEM_data_xl_file, args["OEM_data_1st_cell"],\
            band_count)

        print('directory: ' + directory)
        # create sub-folder for the normalized images
        new_dir = os.path.join(directory, args["norm_sub_dir"])
        if not os.path.exists(new_dir):
            os.mkdir(new_dir)
            
        srch_path = directory + '/*.tif'
        files = glob.glob(srch_path)
        for file in files:
            fileName = os.path.basename(file)
            new_file_path = os.path.join(directory, new_dir, fileName)
            adapt_tiff_file(file, new_file_path, multipliers)

def time(title: str):
    global time_point
    if time_point > 0:
        print_time(timeit.default_timer() - time_point)
    if title != 'end':
        print(title + ': ', end = '')
    time_point = timeit.default_timer()

def print_time(time_span: float):
    hours, remainder = divmod(time_span, 3600)
    minutes, seconds = divmod(remainder, 60)
    milliseconds = int((remainder % 1) * 1000)  # Extract milliseconds
    formatted_time = f"{int(hours):02}:{int(minutes):02}:{int(seconds):02}.{milliseconds:03}"
    print(formatted_time)

time_point: float = 0

procesing_time = 0.
transfer_time  = 0.
file_io_time   = 0.

time('bulk')
main()
time('end')