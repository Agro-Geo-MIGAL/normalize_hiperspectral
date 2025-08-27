import rasterio
import numpy as np
from pathlib import Path
import json
import os
from rasterio.coords import BoundingBox
from rasterio.windows import Window
import cv2
from bisect import bisect_left
import matplotlib.pyplot as plt

def cd_here():
    script_path = Path(__file__)
    script_directory = script_path.parent
    script_directory.resolve()
    os.chdir(script_directory)

def load_json(file_path: str):
    json_file = open(file_path, "r")
    obj = json.load(json_file)
    json_file.close()
    return obj

def get_overlap(bounds_1, bounds_2):    
    left   = max(bounds_1.left,   bounds_2.left)
    right  = min(bounds_1.right,  bounds_2.right)
    top    = min(bounds_1.top,    bounds_2.top)
    bottom = max(bounds_1.bottom, bounds_2.bottom)
    result = BoundingBox(left, bottom, right, top)
    return result

def get_pxl_ind(image, geo_box):    
    left, top     = image.index(geo_box.left, geo_box.top)
    right, bottom = image.index(geo_box.right, geo_box.bottom)
    result = Window(left, top, right-left, bottom-top)
    return result

def get_dark_centers(image):
    contours, _ = cv2.findContours(image, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    centers = []

    for contour in contours:
        M = cv2.moments(contour)
        if M["m00"] != 0:
            cx = int(M["m10"] / M["m00"])
            cy = int(M["m01"] / M["m00"])
            centers.append((cx, cy))
    return centers

def get_window(bbox: BoundingBox):
    return Window(bbox.left, bbox.bottom, bbox.right, bbox.top)

def get_WLs(file_path: str):
    WLs = []
    with open(file_path, 'r') as wl_file:
        for line in wl_file:
            number =  float(line)
            WLs.append(number)
    return WLs

def visualize_zeros(array):
    zero_indices = np.argwhere(array == 0)
    if zero_indices.size == 0:
        print("No zero values found.")
        return

    fig = plt.figure()
    ax = fig.add_subplot(111, projection='3d')
    ax.scatter(zero_indices[:, 0], zero_indices[:, 1], zero_indices[:, 2], c='r', marker='o', label='Zero Values')
    ax.set_xlabel('X Axis')
    ax.set_ylabel('Y Axis')
    ax.set_zlabel('Z Axis')
    ax.set_title('Visualization of Zero Values in 3D Array')
    plt.show()

def main():
    # load arguments from file
    cd_here()
    args =  load_json('arguments.txt')
    x_step = args['x-step']
    y_step = args['y-step']
    z_step = args['z-step']
    output_dir = args['out-path']
    WLs = get_WLs('WLs.txt')
    min_wl = args['min-wl']
    max_wl = args['max-wl']
    min_wl_index = bisect_left(WLs, min_wl)
    max_wl_index = bisect_left(WLs, max_wl) -1


    # initialize statistics object
    # open the two TIFFs
    list_file = Path('paths.txt')
    lines = list_file.read_text().splitlines()
    if len(lines) != 2:
        print("paths.txt must contain exactly two lines")
        return
    path1 = lines[0]
    path2 = lines[1]

    with rasterio.open(path1) as image_1:
        with rasterio.open(path2) as image_2:
            bounds_1 = image_1.bounds
            bounds_2 = image_2.bounds
            OL = get_overlap(bounds_1, bounds_2)

            pixel_ndx_1 = get_pxl_ind(image_1, OL)
            pixel_ndx_2 = get_pxl_ind(image_2, OL)
            width  = pixel_ndx_1.width
            height = pixel_ndx_1.height

            img_1_cutout = image_1.read(window = pixel_ndx_1)
            img_2_cutout = image_2.read(window = pixel_ndx_2)

            # img_1_mini = img_1_cutout[::100, ::100, ::100]
            # img_2_mini = img_2_cutout[::100, ::100, ::100]
            # visualize_zeros(img_1_mini)
            # visualize_zeros(img_1_mini)

            nir_band = img_1_cutout[178, :, :]
            red_band = img_1_cutout[109, :, :]
            ndvi = (nir_band - red_band) / (nir_band + red_band)

            threshold = 0.2
            binary_image = np.zeros_like(ndvi, dtype=np.uint8)
            binary_image[ndvi >= threshold] = 255

            centers = get_dark_centers(binary_image)

            out_path = Path(output_dir)
            if not out_path.exists():
                out_path.mkdir()

            i = 0
            for center in centers:
                i += 1
                index_str = '{:04d}'.format(i)
                file_name = 'center-' + index_str + '.csv'
                file_path = out_path / file_name

                sum_1 = np.zeros((224,))
                sum_2 = np.zeros((224,))
                try:
                    for x in range(-2, 3):
                        for y in range(-2, 3):
                            pixel_1 = img_1_cutout[:, x + center[0], y + center[1]]
                            pixel_2 = img_2_cutout[:, x + center[0], y + center[1]]
                            sum_1 += pixel_1
                            sum_2 += pixel_2
                    if sum_1[111] == 0 or sum_2[111] == 0:
                        continue
                    mean_1 = sum_1 / 25
                    mean_2 = sum_2 / 25
                    
                    with open(str(file_path), 'w') as file:
                        for wl_i in range(min_wl_index, max_wl_index + 1):
                            file.write(str(WLs[wl_i]) + ',' + str(mean_1[wl_i]) + ',' + str(mean_2[wl_i]) + '\n')
                except Exception as e:
                    print(f"An exception of type {type(e).__name__} occurred: {str(e)}")
                    continue
                        
            #
                # for x in range(x_step, width-x_step, x_step):
                #     for y in range(y_step, height-y_step, y_step):

                #         x1 = x + pixel_ndx_1.left
                #         y1 = y + pixel_ndx_1.top
                #         x2 = x + pixel_ndx_2.left
                #         y2 = y + pixel_ndx_2.top
                #         window_1 = Window(x1, y1, 1, 1)
                #         window_2 = Window(x2, y2, 1, 1)
                #         pixel_1 = image_1.read(window = window_1)
                #         pixel_2 = image_2.read(window = window_2)
                #         if len(pixel_1) != 224 or len(pixel_2) != 224:
                #             continue
                #         if pixel_1[111,0,0] == 0 or pixel_2[111,0,0] == 0:
                #             continue

                #         ndvi = NDVI(pixel_1)
                #         ndvi_grp.append(ndvi)
                #         if  ndvi > prev_y_ndvi:
                #             peak_y = y


                #         for z in range(z_step, 224-z_step, z_step):
                #             value_1 = pixel_1[z, 0, 0]
                #             value_2 = pixel_2[z, 0, 0]
                        
                # pass

main()